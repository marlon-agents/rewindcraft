# rewindcraft

Spotify Wrapped, but for a commit graph.

Type a GitHub username, get the year back as a card: contributions, streaks,
best month, best day, stars, languages, the heatmap. Five themes, two formats,
no account, no token, no tracking. Everything comes straight out of GitHub's
public data while you watch.

![card](card-example.png)

## Run it

```bash
python3 wrapped.py
```

Open http://localhost:8000. That's the whole setup: Python 3.8+, standard
library, nothing to pip install for the app itself.

Docker, if you'd rather:

```bash
docker build -t rewindcraft .
docker run -p 8000:8000 rewindcraft
```

## Cards that unfurl in chat

Drop Pillow in (`pip install pillow`, already baked into the Docker image) and
the server renders the landscape card itself:

- `GET /card/<username>.png?theme=neon` → a 1200x630 PNG
- `/?u=<username>` serves Open Graph tags pointing at it, so the link unfurls
  as the card when someone pastes it into a chat or a feed.

## Themes

`neon` (default), `greens`, `ocean`, `sunset`, `paper`. The landscape card is
built for links (1200x630), the vertical one (1080x1350) for stories and
feeds. Both export as PNG from the browser at full size.

## Where the numbers come from

| Stat | Source |
| --- | --- |
| Contributions, streaks, heatmap, best month/day | The public contribution calendar (`github.com/users/<you>/contributions`) |
| Profile, repos, stars, languages | GitHub REST API |
| Pull requests, issues | GitHub search API (year totals) |

A few honest footnotes. Languages are counted by the primary language of each
repo you own (not forks), so it's "what you build with", weighed by repo.
"Current streak" counts back from today, or from yesterday while today is
still in progress. PR and issue counts need GitHub's search API, which is
rate-limited without a token — if it trips, those two show a dash and
everything else still renders. Set `GITHUB_TOKEN` if you want the higher
limit. Nothing is stored; usernames are cached in memory for ten minutes and
forgotten.

## License

MIT. Take it, rename it, ship your own.
