"""TikTok channel plug-in for Agent Reach (https://github.com/Panniantong/agent-reach)."""

from .channel import TikTokChannel


def register() -> TikTokChannel:
    """Add the TikTok channel to Agent Reach's channel registry (idempotent)."""
    from agent_reach.channels import ALL_CHANNELS

    for ch in ALL_CHANNELS:
        if ch.name == "tiktok":
            return ch
    ch = TikTokChannel()
    ALL_CHANNELS.insert(len(ALL_CHANNELS) - 1, ch)  # keep the web fallback last
    return ch
