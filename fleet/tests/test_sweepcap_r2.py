"""Council astra2 HOLD on idlesweep-cap.v2.patch (56768b84): the cap attestation never compared the observed values
to the REQUESTED cap. Repro: old tags and the on-box timer agree on T+8h; a mock acknowledges create-tags shortening
the cap to T+5h but every read-back stays stale. v2: cmd_rearm returned verified=True / status armed for T+5h while
its own autooff.deadline was T+8h. v3: every observed value (sweep-cap tag, shutoff tag, on-box deadline) must equal
the requested / armed cap, and each bounded retry re-describes and re-reads.

Written against the API v2 and v3 share (cmd_rearm, read_caps, attest_problem(tags, ao), cmd_up), so under v2 the
tests fail on the behaviour, not on a missing name."""
import time

from fleet import config, ops, sweepcap
from fleet.tests.fakes import probe_out
from fleet.tests.test_sweepcap_r1 import G5, H, Base


class StaleTags:
    """create-tags is acknowledged ({}), but the write becomes visible only after `lag` later describe-instances
    calls (lag=None: never). The on-box probe (TagProbe) reads the visible tags, so it is stale exactly as long."""

    def __init__(self, fake, lag=None):
        self.fake, self.lag, self.pending, self.seen = fake, lag, [], 0
        self.real_create, self.real_describe = fake.h_create_tags, fake.h_describe_instances
        fake.h_create_tags = self.create
        fake.h_describe_instances = self.describe

    def create(self, args, region):
        self.pending.append((args, region))
        self.seen = 0
        return {}

    def describe(self, args, region):
        if self.pending and self.lag is not None:
            self.seen += 1
            if self.seen > self.lag:
                for a, r in self.pending:
                    self.real_create(a, r)
                self.pending = []
        return self.real_describe(args, region)


class StaleAgreementFails(Base):
    """Tags and the on-box timer agree with each other on the OLD cap: that is never an attestation of the new one."""

    def _arm_then_stale_rearm(self, old_end, new_end):
        d = self.own_box(campaign=G5)
        old = sweepcap.cmd_rearm(end=old_end)["cap"]
        self.assertEqual(sweepcap.recorded(G5)["status"], "armed")
        StaleTags(self.aws, lag=None)
        new = sweepcap.rearm_cap(self.t0, end=new_end)
        with self.assertRaises(sweepcap.RearmFailed) as cm:
            sweepcap.cmd_rearm(end=new_end)
        r = cm.exception.result["results"][0]
        self.assertIsNot(r["verified"], True)
        self.assertEqual(r["autooff"]["deadline"], old)                     # the stale read-back
        self.assertNotEqual(r["result"], "armed")
        self.assertEqual(sweepcap.recorded(G5)["cap"], new)
        self.assertEqual(sweepcap.recorded(G5)["status"], "failed")
        self.assertEqual({t["Key"]: t["Value"] for t in d["Tags"]}[config.SWEEP_CAP_KEY], str(old))
        return old, new

    def test_stale_longer_prior_cap_fails(self):
        """The astra2 repro: armed T+8h, shortened to T+5h, read-backs stay T+8h."""
        old, new = self._arm_then_stale_rearm(self.t0 + 6 * H, self.t0 + 3 * H)
        self.assertEqual((old - self.t0, new - self.t0), (8 * H, 5 * H))

    def test_stale_shorter_prior_cap_fails(self):
        """Armed T+5h, lengthened to T+8h, read-backs stay T+5h."""
        old, new = self._arm_then_stale_rearm(self.t0 + 3 * H, self.t0 + 6 * H)
        self.assertEqual((old - self.t0, new - self.t0), (5 * H, 8 * H))

    def test_stale_result_is_never_armed_with_another_deadline(self):
        """The v2 contradiction itself: no rearm result may say verified/armed for cap C while its own observed
        autooff.deadline != C."""
        self.own_box(campaign=G5)
        sweepcap.cmd_rearm(end=self.t0 + 6 * H)
        StaleTags(self.aws, lag=None)
        try:
            res = sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        except sweepcap.RearmFailed as e:
            res = e.result
        for r in res["results"]:
            if r.get("verified") is True or r.get("result") == "armed":
                self.assertEqual(r["autooff"]["deadline"], res["cap"])
        self.assertNotEqual(res.get("result"), "armed")

    def test_attest_problem_compares_to_the_expected_cap(self):
        old, new = self.t0 + 8 * H, self.t0 + 5 * H
        t = {config.SWEEP_CAP_KEY: str(old), config.SHUTOFF_KEY: str(old)}
        ao = {"source": "tag", "deadline": old}
        self.assertIsNone(sweepcap.attest_problem(t, ao))                  # self-consistent, no expectation
        self.assertIn("requested cap", sweepcap.attest_problem(t, ao, expected=new))
        self.assertIn("requested cap", sweepcap.attest_problem(t, ao, expected=self.t0 + 9 * H))
        tn = {config.SWEEP_CAP_KEY: str(new), config.SHUTOFF_KEY: str(old)}
        self.assertIn("is not the cap", sweepcap.attest_problem(tn, {"source": "tag", "deadline": new}, expected=new))
        tb = {config.SWEEP_CAP_KEY: str(new), config.SHUTOFF_KEY: str(new)}
        self.assertIn("deadline", sweepcap.attest_problem(tb, ao, expected=new))
        self.assertIsNone(sweepcap.attest_problem(tb, {"source": "tag", "deadline": new}, expected=new))


class EventuallyConsistentPasses(Base):
    """The write becomes visible after N stale rounds (< ATTEST_TRIES): each retry re-describes, so it attests."""

    def _run(self, lag):
        d = self.own_box(campaign=G5)
        sweepcap.cmd_rearm(end=self.t0 + 6 * H)
        st = StaleTags(self.aws, lag=lag)
        res = sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        cap = self.t0 + 5 * H
        r = res["results"][0]
        self.assertEqual((res["result"], r["verified"], r["autooff"]["deadline"]), ("armed", True, cap))
        self.assertEqual(r["attest_tries"], lag + 1)
        self.assertEqual(sweepcap.recorded(G5), sweepcap.recorded(G5) | {"cap": cap, "status": "armed"})
        self.assertEqual({t["Key"]: t["Value"] for t in d["Tags"]}[config.SHUTOFF_KEY], str(cap))
        self.assertEqual(st.pending, [])

    def test_matches_after_one_retry(self):
        self._run(1)

    def test_matches_after_three_retries(self):
        self._run(sweepcap.ATTEST_TRIES - 1)

    def test_one_round_too_many_fails(self):
        self.own_box(campaign=G5)
        sweepcap.cmd_rearm(end=self.t0 + 6 * H)
        StaleTags(self.aws, lag=sweepcap.ATTEST_TRIES)
        with self.assertRaises(sweepcap.RearmFailed):
            sweepcap.cmd_rearm(end=self.t0 + 3 * H)
        self.assertEqual(sweepcap.recorded(G5)["status"], "failed")


class GateComparesToTheRecordedCap(Base):
    """The launch gate: a box whose tags and timer agree with each other but not with the recorded cap is not ready."""

    def test_gate_refuses_self_consistent_wrong_cap(self):
        sweepcap.cmd_rearm(end=self.t0 + 4 * H)
        cap = sweepcap.recorded(G5)["cap"]
        real = ops._launch_one if hasattr(ops, "_launch_one") else None
        self.assertIsNotNone(real)
        wrong = cap - H

        def launch_with_wrong_tags(*a, **k):
            out = real(*a, **k)
            for iid, (_, d) in self.aws.instances.items():
                d["Tags"] = [t for t in d["Tags"] if t["Key"] not in (config.SHUTOFF_KEY, config.SWEEP_CAP_KEY)] + [
                    {"Key": config.SHUTOFF_KEY, "Value": str(wrong)}, {"Key": config.SWEEP_CAP_KEY, "Value": str(wrong)}]
            return out

        ops._launch_one = launch_with_wrong_tags
        try:
            self.ssh.probe = {"*": probe_out(deadline=wrong)}
            res = self.up()
        finally:
            ops._launch_one = real
        self.assertNotEqual(res["result"], "ok")
        self.assertFalse(res["boxes"][0]["ready"])
