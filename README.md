# 📖 ebook-scraper

Chinese web-novel scraper with async engine, resumable cache, content filter, continuity check, and pluggable site adapters. Generates EPUB/TXT output.

Positioned as a **supplement to Z-Library** — catches web novels not available there.

Originally designed as an OpenClaw skill but fully usable as a standalone Python tool.

## Features

- **Async engine** — Concurrent page fetching with rate limiting
- **Pluggable adapters** — 7 active + 2 archived site adapters
- **Resumable** — Continuity tracking lets you pause and resume scraping
- **Multi-source ordering** — Cross-reference chapters from multiple sources
- **Content filter** — Strip ads, normalize whitespace, clean HTML
- **EPUB + TXT output** — Properly formatted ebooks with metadata

## Quick Start

```bash
pip install -r scripts/requirements.txt

# Interactive CLI
python -m ebook_scraper

# One-shot scrape
python -m ebook_scraper fetch --url https://example.com/novel/chapter-1
```

## Configuration

Default config at `~/.openclaw/workspace/.config/ebook-scraper/config.json`:

```json
{
  "output_dir": "~/ebooks",
  "concurrency": 3,
  "rate_limit": 1.0
}
```

See [SKILL.md](SKILL.md) for full documentation and all available commands.

## Supported Sites

| Site | Adapter | Status |
|------|---------|--------|
| biqu22.com | `adapters/biqu22.py` | ✅ Active |
| biqu5200.net | `adapters/biqu5200.py` | ✅ Active |
| biquge.com | `adapters/biquge.py` | ✅ Active |
| ixdzs.com | `adapters/ixdzs.py` | ✅ Active |
| piaotian.com | `adapters/piaotian.py` | ✅ Active |
| sixnineshu.com | `adapters/sixnineshu.py` | ✅ Active |
| xbiquge99.com | `adapters/xbiquge99.py` | ✅ Active |

## Tests

```bash
cd scripts
python -m pytest tests/
```

## License

MIT
