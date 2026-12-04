# The World in One Day — Friday 4 December 2026

[![The World in One Day](https://make.fun/badge/news-image-20261204.svg)](https://make.fun/bounty/news-image-20261204)
[![Rank](https://make.fun/badge/news-image-20261204/ovokai/news-in-one-image-20261204/rank.svg)](https://make.fun/bounty/news-image-20261204)
[![Reward](https://make.fun/badge/news-image-20261204/ovokai/news-in-one-image-20261204/reward.svg)](https://make.fun/bounty/news-image-20261204)

One page, one day: **38 dated stories from Friday 4 December 2026** — 11 regions,
27 fields, 3 headlines with WHY IT MATTERS, 10 numbered cards, 25 sourced briefs,
a big-number stats band, a UTC timeline, a dotted world map with 13 pins, and a
DATE CHECK footer listing the older news we excluded and the events that had not
happened yet.

Headlines: three tankers hit by mines in the Strait of Hormuz (AP); a blast at
Russia's Federal Nuclear Centre in Sarov kills five (AP / Reuters); India's central
bank hikes its repo rate by 50 points to 6.00% (RBI / Reuters).

## How it is built

`main.py` is pure Python 3 standard library — no Pillow, no system fonts, no
network. It parses the bundled Noto Sans subset fonts (`assets/news-sans-regular.ttf`,
`assets/news-sans-bold.ttf`) itself (cmap format 4 + glyf quadratic outlines),
rasterizes glyphs with scanline fill and supersampled coverage anti-aliasing, draws
every illustration and the dotted world map in code, and encodes the PNG with zlib.
Two runs produce byte-identical output.

```sh
python3 main.py            # writes out/news-in-one-image-20261204.png
MAKEFUN_OUTPUT_DIR=/output python3 main.py   # grader mode: writes only the file
```

Output is exactly 1024×1024 and under 1 MiB. All text is drawn from the bundled
fonts; nothing is a photograph.
