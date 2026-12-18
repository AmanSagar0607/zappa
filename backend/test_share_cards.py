import time
import unittest
import jwt
import share_cards


class ShareCardTests(unittest.TestCase):
    secret = 'test-only-share-secret-with-at-least-32-characters'

    def test_scoped_round_trip(self):
        token = share_cards.issue(self.secret, 'project-1', 'owner-1', int(time.time()))
        claims = share_cards.verify(self.secret, token)
        self.assertEqual((claims['sub'], claims['owner']), ('project-1', 'owner-1'))
        self.assertEqual(claims['exp'] - claims['iat'], 30 * 86400)

    def test_tampered_and_expired_credentials_are_rejected(self):
        token = share_cards.issue(self.secret, 'project-1', 'owner-1', int(time.time()))
        with self.assertRaises(jwt.InvalidSignatureError):
            share_cards.verify('different-secret-with-at-least-32-characters', token)
        with self.assertRaises(jwt.ExpiredSignatureError):
            share_cards.verify(self.secret, share_cards.issue(self.secret, 'p', 'u', 1))

    def test_wrong_audience_is_rejected(self):
        token = jwt.encode({'sub': 'p', 'owner': 'u', 'aud': 'other-service', 'exp': int(time.time()) + 60, 'iat': int(time.time())}, self.secret, algorithm='HS256')
        with self.assertRaises(jwt.InvalidAudienceError):
            share_cards.verify(self.secret, token)

    def test_unconfigured_sharing_is_rejected(self):
        with self.assertRaises(ValueError):
            share_cards.issue('', 'p', 'u', int(time.time()))
        with self.assertRaises(ValueError):
            share_cards.verify('', 'anything')


if __name__ == '__main__':
    unittest.main()
