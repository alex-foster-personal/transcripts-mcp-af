"""`python -m transcripts_mcp_af`, the same as the `transcripts-mcp-af` command."""

import sys

from transcripts_mcp_af.server import main

if __name__ == "__main__":
    sys.exit(main())
