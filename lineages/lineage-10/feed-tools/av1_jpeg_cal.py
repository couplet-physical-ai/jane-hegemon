import subprocess, sys, io, numpy as np
sys.path.insert(0, '/data/jane-hegemon/wt/era2-feed/scripts')
import feed_measure as FM
from PIL import Image, ImageFilter
rng = np.random.default_rng(2)
NS = float(sys.argv[1])
def av1(fr):
    raw = b''.join(f.tobytes() for f in fr)
    subprocess.run(['ffmpeg','-v','quiet','-y','-f','rawvideo','-pix_fmt','rgb24','-s','640x480','-r','30','-i','-',
        '-c:v','libsvtav1','-svtav1-params','log-level=0','-preset','12','-crf','30','-g','2','-pix_fmt','yuv420p','t.mp4'], input=raw, timeout=300, capture_output=True)
    dec = subprocess.run(['ffmpeg','-v','error','-i','t.mp4','-f','rawvideo','-pix_fmt','rgb24','-'], capture_output=True, timeout=300).stdout
    return list(np.frombuffer(dec, np.uint8).reshape(-1, 480, 640, 3))
def jpg(a, q, sub):
    b = io.BytesIO(); Image.fromarray(a).save(b, 'JPEG', quality=q, subsampling=sub); b.seek(0)
    return np.asarray(Image.open(b).convert('RGB'))
for src in ('kite_top_chunk-000_file-000', 'kite_left_wrist_chunk-000_file-000'):
    base = np.asarray(Image.open(f'/data/jane-hegemon/scratch/era2-feed/real/look/{src}.png').convert('RGB').filter(ImageFilter.GaussianBlur(1.0))).astype(np.float32)
    print(src)
    print("| JPEG q (4:2:0) before AV1 | blk8 after JPEG | blk8 after JPEG+AV1 | temporal @128 |")
    for q in (75, 60, 50, 40, 30):
        fr = [np.clip(base + rng.standard_normal(base.shape) * NS, 0, 255).astype(np.uint8) for _ in range(8)]
        if q: fr = [jpg(f, q, 2) for f in fr]
        b0 = FM.blockiness(fr[:3])
        d = av1(fr)
        t = FM.temporal_noise([(d[i], d[i+2]) for i in range(0, len(d)-2, 2)])
        print(f"| {q} | {b0:.3f} | {FM.blockiness(d[:3]):.3f} | {t[128][0]:.2f} |")
