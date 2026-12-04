"""Run Dramatiq maintenance against an isolated, real Redis process."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from runtime_env.resources import create_redis_config  # noqa: E402
from runtime_env.state import available_port  # noqa: E402
from support import fixture  # noqa: E402


@unittest.skipUnless(os.environ.get("PF_TEST_REDIS_SERVER"), "Set PF_TEST_REDIS_SERVER to an isolated Redis executable")
class RedisAcl(unittest.TestCase):
    def setUp(self):
        import redis
        from dramatiq.brokers import redis as broker_module

        self.redis = redis
        self.script = (Path(broker_module.__file__).with_suffix("") / "dispatch.lua").read_text()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.registry, self.value, _ = fixture(Path(self.temp.name))
        self.value["ports"]["redis"] = available_port(set())
        self.namespace = self.value["queue_namespace"]
        create_redis_config(self.registry, self.value)
        self.config = Path(self.value["redis_dir"]) / "redis.conf"

    def start_server(self, *, legacy=False):
        if legacy:
            self.config.write_text(self.config.read_text().replace(" +keys", ""))
        self.process = subprocess.Popen(
            [os.environ["PF_TEST_REDIS_SERVER"], self.config.name], cwd=self.config.parent,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        self.addCleanup(self.stop_server)
        private = self.registry.secrets(self.value)
        options = {"host": "127.0.0.1", "port": self.value["ports"]["redis"],
                   "socket_connect_timeout": 0.2, "socket_timeout": 1,
                   "retry": self.redis.retry.Retry(self.redis.backoff.NoBackoff(), 0)}
        self.admin = self.redis.Redis(**options, username="pf_admin", password=private["redis_admin"])
        self.app = self.redis.Redis(**options, username="pf_app", password=private["redis_app"])
        self.addCleanup(self.admin.close)
        self.addCleanup(self.app.close)
        deadline = time.monotonic() + 5
        while True:
            self.assertIsNone(self.process.poll(), "Isolated Redis exited during startup")
            try:
                if self.admin.ping():
                    break
            except (self.redis.ConnectionError, self.redis.TimeoutError):
                pass
            if time.monotonic() >= deadline:
                self.fail("Isolated Redis did not become ready")
            time.sleep(0.05)
        self.admin.zadd(f"{self.namespace}:__heartbeats__", {"dead-fixture-worker": 0})

    def stop_server(self):
        if self.process.poll() is None:
            self.process.terminate()
        self.process.wait(timeout=5)

    def maintain(self):
        return self.app.eval(self.script, 1, self.namespace, "fetch", int(time.time() * 1000),
                             "fixture", "live-fixture-worker", 60000, 60000, 1, 1000, 1)

    def test_old_acl_reproduces_lua_keys_denial(self):
        self.start_server(legacy=True)
        with self.assertRaises(self.redis.ResponseError):
            self.maintain()
        log = self.admin.acl_log(1)[0]
        self.assertEqual((log["reason"], log["context"], log["object"]), ("command", "lua", "keys"))

    def test_maintenance_recovers_delivery_without_admin_permissions(self):
        self.start_server()
        self.admin.sadd(f"{self.namespace}:__acks__.dead-fixture-worker.fixture", "fixture-message")
        self.admin.hset(f"{self.namespace}:fixture.msgs", "fixture-message", b"isolated-fixture-payload")
        self.admin.zadd(f"{self.namespace}:fixture.XQ", {"expired-fixture-message": 0})
        self.admin.hset(f"{self.namespace}:fixture.XQ.msgs", "expired-fixture-message", b"expired-fixture")
        self.assertEqual(self.maintain(), [b"isolated-fixture-payload"])
        self.assertIsNone(self.admin.zscore(f"{self.namespace}:__heartbeats__", "dead-fixture-worker"))
        self.assertFalse(self.admin.exists(f"{self.namespace}:fixture.XQ", f"{self.namespace}:fixture.XQ.msgs"))
        self.assertEqual(self.admin.acl_log(), [])
        self.admin.set("another-namespace:value", "private-fixture")
        for command in (("FLUSHDB",), ("FLUSHALL",), ("SHUTDOWN",), ("CONFIG", "GET", "port"),
                        ("ACL", "LIST"), ("GET", "another-namespace:value")):
            with self.subTest(command=command), self.assertRaises(self.redis.exceptions.NoPermissionError):
                self.app.execute_command(*command)
        self.assertTrue(self.admin.ping())


if __name__ == "__main__":
    unittest.main()
