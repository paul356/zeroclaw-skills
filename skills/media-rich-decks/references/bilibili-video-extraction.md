# Bilibili video extraction & cutting (yt-dlp blocked → browser CDP)

Working path when yt-dlp fails with `HTTP 412 Precondition Failed` (Bilibili anti-bot) and page HTML has no direct mp4/m3u8.

## 1. Capture m4s stream URLs

- Open the video page in a real browser (browser_exec).
- Enable network capture: `cdp('Network.enable')`, then start playback.
- Collect the `.m4s` stream URLs (video and audio are SEPARATE streams) plus headers, export the URL list to a file, e.g. `/tmp/bili_stream_urls.txt`.
- Video m4s is the big one (~37MB for 19min), audio m4s smaller (~9.5MB).

## 2. Download + merge

- `curl` each m4s with the page's Referer (`https://www.bilibili.com/`) and a browser UA — without the Referer the download is rejected.
- Merge: `ffmpeg -i video.m4s -i audio.m4s -c copy merged.mp4` (add `-bsf:a aac_adtstoasc` if the audio demuxes oddly).
- Check the real resolution/codec of the result (`ffprobe`) before planning cuts.

## 3. Locate segments by frame-sampling + vision

Don't guess timestamps. Sample frames across the whole clip, stitch 3×3 grids, and vision-QA each grid to map content → time ranges:

```bash
ffmpeg -i full.mp4 -vf fps=1/8 frames/f_%04d.jpg
montage frames/*.jpg -tile 3x3 -geometry +4+4 grid_%03d.jpg  # or PIL
```

Watch for: theme transitions (content stops, sponsor/ad block starts — often at the TAIL, cut it out of every segment), and per-topic ranges (awards/volunteers 0-100s, beds ~116s, food ~226-244s).

## 4. Cut segments

```bash
ffmpeg -i full.mp4 -ss START -to END -vf scale=720:-2 -c:v libx264 -crf 26 -c:a aac -b:a 96k seg_name.mp4
```

Keep segments 20-30s — enough for a point, short enough to watch in a deck. Store final clips + poster frames in the deck's `assets/` with content-true names.
