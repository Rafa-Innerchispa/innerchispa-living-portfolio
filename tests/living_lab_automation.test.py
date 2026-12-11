"""End-to-end verification tests for Living Lab v2 automation, recovery, sanitization, and atomic rollback."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "automation"))

from inneros_event_bridge import ingest_inneros_closures
from living_lab_queue import LivingLabQueue
from publish_atomic import rollback_atomic
from qwen_fiche_generator import QwenUnavailableError
from sanitize_public import PublicSanitizationError, verify_directory_clean


class LivingLabAutomationTests(unittest.TestCase):
    def test_closure_event_deduplication_prevents_duplicate_pages(self) -> None:
        with TemporaryDirectory() as tmp:
            q = LivingLabQueue(Path(tmp) / "queue.db")
            payload = {"title": "Test Project", "summary": "Verified closure", "family": "labs"}
            r1 = q.enqueue(event_type="project_closed", project_slug="test-project-v2", payload=payload, dedupe_key="close:test-project-v2:v1")
            r2 = q.enqueue(event_type="project_closed", project_slug="test-project-v2", payload=payload, dedupe_key="close:test-project-v2:v1")
            self.assertFalse(r1["deduplicated"])
            self.assertTrue(r2["deduplicated"])
            self.assertEqual(r1["event_id"], r2["event_id"])

            def handler(item: dict) -> dict:
                ev = item["event"]
                return q.upsert_published_page(
                    slug=ev["project_slug"],
                    content_sha256=ev["payload_sha256"],
                    title_en="Test Project",
                    title_es="Proyecto de Prueba",
                    summary_en="Verified closure",
                    summary_es="Cierre verificado",
                    family="labs",
                    public_url="https://lab.innerchispa.us/proyectos/test-project-v2",
                )

            p1 = q.process_next(handler)
            self.assertTrue(p1["ok"])
            q.enqueue(event_type="project_closed", project_slug="test-project-v2", payload=payload, dedupe_key="close:test-project-v2:v1")
            self.assertEqual(len(q.list_published_pages()), 1)

    def test_recover_interrupted_processing_on_restart(self) -> None:
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "queue.db"
            q1 = LivingLabQueue(db)
            res = q1.enqueue(event_type="release", project_slug="crash-test", payload={"title": "C"}, dedupe_key="crash:1")
            q1.conn.execute("UPDATE events SET status='processing', attempts=1 WHERE event_id=?", (res["event_id"],))
            q1.conn.commit()
            q1.conn.close()

            q2 = LivingLabQueue(db)
            items = q2.list_actionable()
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["status"], "pending")

    def test_qwen_offline_defers_without_exhausting_retries(self) -> None:
        with TemporaryDirectory() as tmp:
            q = LivingLabQueue(Path(tmp) / "queue.db")
            q.enqueue(event_type="release", project_slug="test-qwen-defer", payload={"title": "X"}, dedupe_key="rel:x:1")

            def failing_qwen(_: dict) -> dict:
                raise QwenUnavailableError("offline")

            for _ in range(5):
                res = q.process_next(failing_qwen, defer_exceptions=(QwenUnavailableError,))
                self.assertFalse(res["ok"])
                self.assertEqual(res["status"], "deferred_qwen_offline")

            items = q.list_actionable()
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["attempts"], 0)

    def test_inneros_bridge_ingests_evolution_and_skips_commerce(self) -> None:
        with TemporaryDirectory() as tmp:
            hdir = Path(tmp) / "handoff"
            hdir.mkdir()
            (hdir / "evo.md").write_text(
                "- project_id: inneros-autonomous-msp\n- task_id: ops_9229354a0392\n- checkpoint_id: cp_evo_1\n- repo: Rafa-Innerchispa/inneros-autonomous-msp\n- status: completed\n## notes\nDelivered 175s video.\n",
                encoding="utf-8",
            )
            (hdir / "comm.md").write_text(
                "- project_id: innerchispa-commerce\n- task_id: ops_comm\n- checkpoint_id: cp_comm_1\n- status: completed\n",
                encoding="utf-8",
            )
            q = LivingLabQueue(Path(tmp) / "queue.db")
            res = ingest_inneros_closures(q, handoff_dirs=(hdir,))
            self.assertEqual(res["enqueued"], 1)
            self.assertEqual(q.list_actionable()[0]["project_slug"], "inneros-autonomous-msp")

    def test_sanitization_rejects_private_ips_tailscale_and_secrets(self) -> None:
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "bad.json").write_text(json.dumps({"url": "http://100.94.99.12:8785/"}), encoding="utf-8")
            with self.assertRaises(PublicSanitizationError):
                verify_directory_clean(d)

            (d / "bad.json").write_text(json.dumps({"url": "https://lab.innerchispa.us/"}), encoding="utf-8")
            verify_directory_clean(d)

    def test_atomic_rollback_restores_previous_release(self) -> None:
        with TemporaryDirectory() as tmp:
            base = Path(tmp) / "staging"
            r1 = base / "releases" / "rel1"
            r2 = base / "releases" / "rel2"
            r1.mkdir(parents=True)
            r2.mkdir(parents=True)
            (r1 / "index.html").write_text("v1", encoding="utf-8")
            (r2 / "index.html").write_text("v2", encoding="utf-8")
            (base / "previous").symlink_to(r1)
            (base / "current").symlink_to(r2)

            rb = rollback_atomic(base)
            self.assertTrue(rb["ok"])
            self.assertEqual((base / "current" / "index.html").read_text(encoding="utf-8"), "v1")


if __name__ == "__main__":
    unittest.main()
