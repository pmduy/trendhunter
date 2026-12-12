"""`agent-reach` with the TikTok channel added: every agent-reach command keeps working.

    python -m agent_reach_tiktok tiktok trending --region VN
    python -m agent_reach_tiktok channels
"""

import sys

from . import register

register()

from agent_reach.cli import main  # noqa: E402

sys.argv[0] = "agent-reach"
main()
