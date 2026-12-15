from pathlib import Path
import unittest


class AgentPositionsTableSecurityTests(unittest.TestCase):
    def test_position_table_uses_text_nodes_for_database_values(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "html"
            / "agent"
            / "js"
            / "agent-positions-table.js"
        ).read_text(encoding="utf-8")

        self.assertNotIn("innerHTML", source)
        self.assertIn("motifCell.textContent = cleanMotif", source)
        self.assertIn("typeCell.textContent", source)
        self.assertIn("statusBadge.textContent", source)
        self.assertIn("tbody.replaceChildren()", source)


if __name__ == "__main__":
    unittest.main()
