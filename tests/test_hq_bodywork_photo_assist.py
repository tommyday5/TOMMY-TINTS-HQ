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


def entry(number=1, **overrides):
    body = dict(photo_number=number, photo_quality="usable", visible_observations=["dent"],
                inspection_unknowns=["blend_or_colour_match", "inner_damage"])
    body.update(overrides)
    return body


def assessment(**overrides):
    body = dict(photos=[entry()], matching="single", next_view="adjacent_panels")
    body.update(overrides)
    return {"status": "completed", "output": [
        {"type": "reasoning"},
        {"type": "message", "content": [{"type": "output_text", "text": json.dumps(body)}]},
    ]}


def prepare(previews, **kwargs):
    _, digest = photo.reviewed_preview_set(previews)
    kwargs.setdefault("reviewed_digest", digest)
    return photo.prepare_request(previews, **kwargs)


def parse(response, previews=None, **kwargs):
    previews = [preview()] if previews is None else previews
    _, digest = photo.reviewed_preview_set(previews)
    kwargs.setdefault("submitted_digest", digest)
    return photo.parse_observations(response, current_previews=previews, **kwargs)


class BodyworkPhotoContractTest(unittest.TestCase):
    def test_explicit_transfer_exact_attachment_and_no_metadata(self):
        for consent in (None, False, "true", 1):
            with self.assertRaisesRegex(ValueError, "Confirm"):
                prepare([preview()], model="synthetic", approved_transfer=consent)
        result = prepare([preview()], model="synthetic", approved_transfer=True)
        self.assertIs(result["store"], False)
        self.assertNotIn("tools", result)
        schema = result["text"]["format"]
        self.assertIs(schema["strict"], True)
        self.assertIs(schema["schema"]["additionalProperties"], False)
        self.assertNotIn("selling_price", schema["schema"]["properties"])
        contents = result["input"][0]["content"]
        self.assertEqual([x["type"] for x in contents], ["input_text", "input_text", "input_image"])
        sent = base64.b64decode(contents[2]["image_url"].split(",", 1)[1])
        self.assertEqual(sent, preview(metadata=False))
        self.assertNotIn(b"private", sent)

    def test_reject_malformed_oversized_or_nonstill_input(self):
        valid = preview(metadata=False)
        with self.assertRaisesRegex(ValueError, "one to three"):
            prepare([valid] * 4, model="synthetic", approved_transfer=True)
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
        result = parse(assessment())
        self.assertEqual(result["photos"][0]["visible_observations"], ["dent"])
        self.assertEqual(result["photos"][0]["inspection_unknowns"], ["blend_or_colour_match", "inner_damage"])
        self.assertTrue(result["owner_review_required"])
        self.assertTrue(result["hidden_damage_not_assessed"])
        self.assertFalse(result["scope_confirmed"])
        for key in ("estimated_hours", "materials_estimate", "recommended_price_pence",
                    "protected_floor_pence", "headroom_pence"):
            self.assertIsNone(result[key])
        inadequate = parse(
            assessment(photos=[entry(photo_quality="inadequate", visible_observations=[])], next_view="wide_panel")
        )
        self.assertEqual(inadequate["photos"][0]["visible_observations"], [])

    def test_refusal_incomplete_duplicate_or_fabricated_output_is_rejected(self):
        repeated_field = assessment()
        segment = repeated_field["output"][-1]["content"][0]
        segment["text"] = segment["text"].replace("{", '{"next_view":"none",', 1)
        bad = (
            {"status": "incomplete", "output": []},
            {"status": "completed", "output": [{"type": "message", "content": [{"type": "refusal"}]}]},
            {"status": "completed", "output": [{"type": "function_call"}]},
            repeated_field, assessment(price=375), assessment(hours=4), assessment(materials="paint"),
            assessment(photos=[entry(visible_observations=["dent", "dent"])]),
            assessment(photos=[entry(visible_observations=[{"registration": "A1"}])]),
            assessment(photos=[entry(photo_quality="inadequate")]), assessment(photos=[entry(inspection_unknowns=["no_hidden_damage"])]),
        )
        for answer in bad:
            with self.subTest(answer=answer), self.assertRaises(ValueError):
                parse(answer)

    def test_clear_dent_and_blurred_wide_photo_are_not_pooled(self):
        # Synthetic pixel previews and mocked model findings, not a vision accuracy test.
        photos = [preview(), preview(raw=b"\x00" * 7)]
        response = assessment(photos=[
            entry(), entry(2, photo_quality="inadequate", visible_observations=[],
                           inspection_unknowns=["panel_alignment", "inner_damage", "blend_or_colour_match"]),
        ], matching="uncertain", next_view="wide_panel")
        result = parse(response, photos)
        self.assertEqual(result["photos"][0]["visible_observations"], ["dent"])
        self.assertEqual(result["photos"][1]["visible_observations"], [])
        self.assertEqual(result["next_view"], "wide_panel")
        self.assertEqual(result["review_action"], "select_matching_photos")
        self.assertFalse(result["pooling_allowed"])
        self.assertFalse(result["scope_confirmed"])
        self.assertIsNone(result["estimated_hours"])
        self.assertNotIn("visible_observations", result)
        for bad in [
            assessment(photos=[entry(), entry(2, photo_quality="inadequate",
                        visible_observations=["possible_body_line_change"])], matching="uncertain"),
            assessment(photos=[entry(), entry(2, photo_quality="limited",
                        visible_observations=["panel_gap_visible"])], matching="appears_matching"),
            assessment(photos=[entry(), entry(1)], matching="conflicting"),
            assessment(photos=[entry()], matching="single"),
            assessment(photos=[entry(), entry(2, photo_quality="inadequate",
                        visible_observations=[])], matching="uncertain", next_view="none"),
        ]:
            with self.assertRaises(ValueError):
                parse(bad, photos)
        conflict = parse(assessment(photos=[entry(), entry(2)], matching="conflicting"), photos)
        self.assertEqual(conflict["review_action"], "select_matching_photos")
        self.assertFalse(conflict["pooling_allowed"])

    def test_review_digest_binds_exact_normalized_pixels_and_order(self):
        first, second = preview(), preview(raw=b"\x00" * 7)
        normalized, digest = photo.reviewed_preview_set([first, second])
        request = photo.prepare_request([first, second], model="synthetic",
                                        approved_transfer=True, reviewed_digest=digest)
        images = [x for x in request["input"][0]["content"] if x["type"] == "input_image"]
        self.assertEqual(tuple(base64.b64decode(x["image_url"].split(",", 1)[1])
                               for x in images), normalized)
        for changed in ([second, first], [first], [first, preview(raw=b"\x00" + b"\x01" * 6)]):
            with self.assertRaisesRegex(ValueError, "exact current"):
                photo.prepare_request(changed, model="synthetic", approved_transfer=True,
                                      reviewed_digest=digest)
            with self.assertRaisesRegex(ValueError, "Photos changed"):
                photo.parse_observations(assessment(), submitted_digest=digest, current_previews=changed)
        with self.assertRaisesRegex(ValueError, "exact current"):
            photo.prepare_request([first, second], model="synthetic", approved_transfer=True)


    def test_rgba_requires_opaque_decoded_pixels_for_exact_visible_review(self):
        def rgba(raw):
            header = struct.pack(">IIBBBBB", 2, 2, 8, 6, 0, 0, 0)
            return (photo.SIGNATURE + photo._chunk(b"IHDR", header)
                    + photo._chunk(b"IDAT", zlib.compress(raw))
                    + photo._chunk(b"IEND", b""))

        # For each filter, use opaque two-pixel rows with arbitrary RGB data.
        alpha_rows = {
            0: ((255, 255), (255, 255)),
            1: ((255, 0), (255, 0)),
            2: ((255, 255), (0, 0)),
            3: ((255, 128), (128, 0)),
            4: ((255, 0), (0, 0)),
        }
        for filter_type, rows in alpha_rows.items():
            def pixels(alphas):
                return b"".join(bytes([filter_type, 12, 34, 56, x, 78, 90, 123, y])
                                for x, y in alphas)
            with self.subTest(filter_type=filter_type):
                valid = rgba(pixels(rows))
                self.assertEqual(photo.normalized_preview(valid), valid)
                for index in (4, 8, 13, 17):
                    changed = bytearray(pixels(rows))
                    changed[index] ^= 1
                    with self.assertRaisesRegex(ValueError, "opaque"):
                        photo.normalized_preview(rgba(bytes(changed)))
        # A zero-alpha pixel with nonzero RGB must never be transferred.
        hidden = rgba(bytes([0, 123, 45, 67, 0, 0, 0, 0, 255]) * 2)
        with self.assertRaisesRegex(ValueError, "opaque"):
            photo.reviewed_preview_set([hidden])
