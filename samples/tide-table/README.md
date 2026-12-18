# Lantern Harbour tide table

Lantern Harbour is fictional. Its tide table gives the height above chart datum
at each hour of one example day. Two roughly half-day tides and a smaller daily
tide add to a mean water height of 2.4 metres. Each constituent has its own
amplitude, angular speed and phase at midnight in `tides.py`.

With Python 3.11 in a fresh virtual environment, run from this directory:

```sh
python -m pip install --no-index --find-links vendor --require-hashes -r requirements.txt
python tides.py
```

The archive includes the formatting library as a wheel. The rebuild compares the
output, including its final newline, with the SHA-256 recorded in `afterlife.toml`.
