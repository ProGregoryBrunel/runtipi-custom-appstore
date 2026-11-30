import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from select_nod_candidate import classify

class CandidateTests(unittest.TestCase):
    def test_contract(self):
        for path in ("deployment/self-host/docker-compose.yml","Dockerfile.browser","src/providers/docker/workspace-network.sh"):
            self.assertEqual(classify([path],complete=True),"review_contract")
    def test_sensitive(self):
        for path in ("src/server/db.ts","src/server/vault-access.ts","src/runtime/index.ts","src/providers/docker/index.ts","src/server/unknown.ts"):
            self.assertEqual(classify([path],complete=True),"review_sensitive")
    def test_non_contract(self):
        self.assertEqual(classify(["src/web/pages/chat.tsx","docs/a.md"],complete=True),"candidate")
    def test_truncated(self):
        self.assertEqual(classify(["docs/a.md"],complete=False),"review_contract")
if __name__=="__main__":
    unittest.main()
