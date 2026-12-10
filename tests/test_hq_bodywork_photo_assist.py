import base64
import json
import struct
import unittest
import zlib

import hq_bodywork_photo_assist as photo


def preview(*, width=2, height=1, raw=b"\x00\xff\x20\x00\x00\x30\xff", metadata=True, tail=b"", extra=b""):
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"".join((
        photo.SIGNATURE, photo._chunk(b"IHDR", header),
        photo._chunk(b"tEXt", b"source\x00synthetic first private value") if metadata else b"",
        photo._chunk(b"IDAT", zlib.compress(raw) + extra),
        photo._chunk(b"eXIf", b"synthetic private metadata") if metadata else b"",
        photo._chunk(b"IEND", b""), tail
    ))


def assessment(**overrides):
    body = dict(photo_quality="usable", visible_observations=["dent"],
                inspection_unknowns=["blend_or_colour_match", "inner_damage"], next_view="adjacent_panels")
    body.update(overrides)
    return {"status": "completed", "output": [
        {"type": "reasoning"},
        {"type": "message", "content": [{"type": "output_text", "text": json.dumps(body)}]},
    ]}


class BodyworkPhotoContractTest(unittest.TestCase):
    def test_explicit_transfer_exact_attachment_and_no_metadata(self):
        for consent in (None, False, "true", 1):
            with self.assertRaisesRegex(ValueError, "Confirm"):
                photo.prepare_request([preview()], model="synthetic", approved_transfer=consent)
        result = photo.prepare_request([preview()], model="synthetic", approved_transfer=True)
        self.assertIs(result["store"], False)
        self.assertNotIn("tools", result)
        schema = result["text"]["format"]
        self.assertIs(schema["strict"], True)
        self.assertIs(schema["schema"]["additionalProperties"], False)
        self.assertNotIn("selling_price", schema["schema"]["properties"])
        contents = result["input"][0]["content"]
        self.assertEqual([x["type"] for x in contents], ["input_text", "input_image"])
        sent = base64.b64decode(contents[1]["image_url"].split(",", 1)[1])
        self.assertEqual(sent, preview(metadata=False))
        self.assertNotIn(b"private", sent)

    def test_reject_malformed_oversized_or_nonstill_input(self):
        valid = preview(metadata=False)
        with self.assertRaisesRegex(ValueError, "one to three"):
            photo.prepare_request([valid] * 4, model="synthetic", approved_transfer=True)
        for bad in (
            "https://example.invalid/ph.png", valid + b"TRAILER", valid[:-1],
            preview(width=1601), preview(raw=b"\x00" * 10_000), preview(raw=b"\x05" + b"\x00" * 6),
            preview(extra=zlib.compress(b"hidden")), b"x" * (photo.MAX_BYTES + 1),
            valid[:33] + photo._chunk(b"acTL", b"") + valid[33:],
            valid[:33] + bytes([valid[33] ^ 0x40]) + valid[34:],
        ):
            with self.subTest(kind=type(bad), size=len(bad)), self.assertRaises(ValueError):
                photo.normalized_preview(bad)

    def test_only_observations_unknowns_and_private_review_support(self):
        result = photo.parse_observations(assessment())
        self.assertEqual(result["visible_observations"], ["dent"])
        self.assertEqual(result["inspection_unknowns"], ["blend_or_colour_match", "inner_damage"])
        self.assertTrue(result["owner_review_required"])
        self.assertTrue(result["hidden_damage_not_assessed"])
        self.assertFalse(result["scope_confirmed"])
        for key in ("estimated_hours", "materials_estimate", "recommended_price_pence",
                    "protected_floor_pence", "headroom_pence"):
            self.assertIsNone(result[key])
        inadequate = photo.parse_observations(
            assessment(photo_quality="inadequate", visible_observations=[], next_view="wide_panel")
        )
        self.assertEqual(inadequate["visible_observations"], [])

    def test_refusal_incomplete_duplicate_or_fabricated_output_is_rejected(self):
        repeated_field = assessment()
        segment = repeated_field["output"][-1]["content"][0]
        segment["text"] = segment["text"].replace("{", '{"next_view":"none",', 1)
        bad = (
            {"status": "incomplete", "output": []},
            {"status": "completed", "output": [{"type": "message", "content": [{"type": "refusal"}]}]},
            {"status": "completed", "output": [{"type": "function_call"}]},
            repeated_field, assessment(price=375), assessment(hours=4), assessment(materials="paint"),
            assessment(visible_observations=["dent", "dent"]),
            assessment(visible_observations=[{"registration": "A1"}]),
            assessment(photo_quality="inadequate"), assessment(inspection_unknowns=["no_hidden_damage"]),
        )
        for answer in bad:
            with self.subTest(answer=answer), self.assertRaises(ValueError):
                photo.parse_observations(answer)
