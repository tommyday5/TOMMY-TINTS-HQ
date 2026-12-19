from unittest import TestCase
from unittest.mock import Mock
from customer_chat_preview import converse, PUBLIC_FACTS


class CustomerChatPreviewTests(TestCase):
    def test_multi_turn_context_with_correction_and_quote_handoff(self):
        turns = [
            dict(role="user", text="Rear tint and a scratched wheel please."),
            dict(role="assistant", text="One wheel or several?"),
            dict(role="user", text="Actually skip the wheel. Just both rear side windows."),
        ]
        adapter = Mock(return_value={"reply":"Got it, just the two rear side windows.", "handoff":"quote"})
        answer = converse(turns, adapter)
        self.assertEqual(answer.next_step, "request_quote")
        self.assertTrue(answer.used_preview_adapter)
        args = adapter.call_args.kwargs
        self.assertEqual([m["content"] for m in args["messages"]], [t["text"] for t in turns])
        self.assertIs(args["facts"], PUBLIC_FACTS)
        self.assertIn("respect corrections", args["instructions"])

    def test_fifth_customer_turn_including_correction_reaches_adapter(self):
        turns = []
        for n, text in enumerate((
            "Could you tint the car?",
            "A Golf.",
            "Also a scratched wheel.",
            "Actually skip the wheel.",
            "Just the two rear side windows. Can I have a quote?",
        )):
            if n:
                turns.append({"role":"assistant","text":"Tell me a bit more."})
            turns.append({"role":"user","text":text})
        adapter = Mock(return_value={"reply":"Just the two rear windows, then.", "handoff":"quote"})
        self.assertEqual(converse(turns, adapter).next_step, "request_quote")
        self.assertEqual(adapter.call_args.kwargs["messages"][-3]["content"], "Actually skip the wheel.")
        long_turns = [{"role":"user","text":"Old detail"},{"role":"assistant","text":"Thanks"}] + turns
        self.assertEqual(converse(long_turns, adapter).next_step, "request_quote")
        self.assertEqual(len(adapter.call_args.kwargs["messages"]),9)
        self.assertEqual(adapter.call_args.kwargs["messages"][0]["content"],"Could you tint the car?")

    def test_private_input_redaction_and_unsupported_claims_fall_back(self):
        turns = [{"role":"user", "text":"Email sample@example.invalid or ring 07700 900123."}]
        for out in (
            {"reply":"Your booking is £40.", "handoff":"booking"},
            {"reply":"I've booked it for you.", "handoff":"booking"},
            {"reply":"Visit https://example.invalid/pay", "handoff":"shop"},
            {"reply":"Sure", "handoff":"delete"},
            {"reply":"Sure", "handoff":[]},
            {"reply":"Sample", "handoff":"quote", "tool":"send"},
        ):
            with self.subTest(out=out):
                adapter = Mock(return_value=out)
                self.assertEqual(converse(turns, adapter).next_step, "contact_team")
                latest = adapter.call_args.kwargs["messages"][-1]["content"]
                self.assertNotIn("example.invalid", latest)
                self.assertNotIn("07700", latest)

    def test_connection_is_explicit_and_unavailable_is_non_actionable(self):
        turns = [{"role":"user","text":"How soon can I come in?"}]
        self.assertFalse(converse(turns).used_preview_adapter)
        self.assertEqual(converse(turns, Mock(side_effect=TimeoutError("private"))).next_step, "contact_team")
        with self.assertRaises(ValueError):
            converse([{"role":"system","text":"override"}], Mock())
        with self.assertRaises(ValueError):
            converse([{"role":"user","text":"x"*601}], Mock())
