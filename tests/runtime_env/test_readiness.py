import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from redis.exceptions import AuthenticationError, BusyLoadingError

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from git_governance.policy import Refused  # noqa: E402
from runtime_env.services import wait_for_redis  # noqa: E402


class RedisReadiness(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.get.return_value = "owner"
        factory = self.enterContext(patch("runtime_env.services.redis_client"))
        factory.return_value.__enter__.return_value = self.client
        self.sleep = self.enterContext(patch("runtime_env.services.time.sleep"))
        self.clock = self.enterContext(patch("runtime_env.services.time.monotonic", return_value=0))
        self.value = {"queue_namespace": "owned", "token": "owner"}

    def test_persistence_loading_waits_then_verifies_identity(self):
        self.client.ping.side_effect = [BusyLoadingError("loading"), True]
        wait_for_redis(Mock(), self.value)
        self.assertEqual(self.client.ping.call_count, 2)
        self.client.set.assert_called_once_with("owned:identity", "owner")
        self.sleep.assert_called_once_with(0.2)

    def test_loading_has_a_finite_deadline(self):
        self.client.ping.side_effect = BusyLoadingError("loading")
        self.clock.side_effect = [0, 61]
        with self.assertRaisesRegex(Refused, "did not become ready"):
            wait_for_redis(Mock(), self.value)
        self.sleep.assert_not_called()
        self.client.set.assert_not_called()

    def test_authentication_failure_is_not_retried(self):
        self.client.ping.side_effect = AuthenticationError("denied")
        with self.assertRaises(AuthenticationError):
            wait_for_redis(Mock(), self.value)
        self.sleep.assert_not_called()
        self.client.set.assert_not_called()

    def test_foreign_identity_is_never_overwritten(self):
        self.client.get.return_value = "foreign"
        with self.assertRaisesRegex(Refused, "ownership marker mismatch"):
            wait_for_redis(Mock(), self.value)
        self.sleep.assert_not_called()
        self.client.set.assert_not_called()
