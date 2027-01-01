"""No network or mailbox required: fixed diagnostics for provider failures."""
import json
import unittest

import requests
import hq_gmail_enquiries as gmail


def error(status, payload):
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps(payload).encode()
    return requests.HTTPError(response=response)


class GmailErrorDiagnosticsTests(unittest.TestCase):
    def check(self, status, payload, code):
        diag, action = gmail.profile_error_diagnostic(error(status, payload))
        self.assertIn(f'[{code}]', diag)
        self.assertNotIn('secret-provider-value', diag + action)
        return action

    def test_429_even_without_structured_reason(self):
        for payload in ({}, {'error': 'secret-provider-value'},
                        {'error': {'errors': [{'reason': 'SERVICE_DISABLED'}],
                                   'message': 'secret-provider-value'}}):
            with self.subTest(payload=payload):
                action = self.check(429, payload, 'quota_limit')
                self.assertIn('Wait before retrying', action)
                self.assertNotIn('Retry Connect Gmail', action)
                self.assertNotIn('Enable gmail.googleapis.com', action)

    def test_5xx_not_an_oauth_failure(self):
        for status in (500, 502, 503, 504):
            with self.subTest(status=status):
                action = self.check(status, {'error': {'message': 'secret-provider-value'}},
                                    'provider_unavailable')
                self.assertIn('Retry later', action)
                self.assertNotIn('Retry Connect Gmail', action)

    def test_malformed_reason_does_not_hide_later_safe_detail(self):
        prefix = {'@type': 'type.googleapis.com/google.rpc.ErrorInfo', 'domain': 'googleapis.com'}
        self.check(403, {'error': {'details': [
            {**prefix, 'reason': ['secret-provider-value']},
            {**prefix, 'reason': 'RATE_LIMIT_EXCEEDED'},
        ]}}, 'quota_limit')

    def test_auth_and_unknown_still_distinct(self):
        self.check(401, {}, 'authError')
        self.check(403, {'error': {'message': 'secret-provider-value'}}, 'forbidden_unknown')
        self.check(403, {'error': {'errors': [{'reason': 'domainPolicy'}]}}, 'workspace_policy')
        self.check(403, {'error': {'errors': [{'reason': 'insufficientPermissions'}]}}, 'scope_insufficient')
        self.check(403, {'error': {'errors': [{'reason': 'SERVICE_DISABLED'}]}}, 'api_disabled')


if __name__ == '__main__':
    unittest.main()
