import subprocess, sys, numpy as np
sys.path.insert(0, '/data/jane-hegemon/wt/era2-feed/scripts')
import feed_measure as FM
from PIL import Image, ImageFilter
base = Image.open('/data/jane-hegemon/scratch/era2-feed/real/look/kite_top_chunk-000_file-000.png').convert('RGB')
base = np.asarray(base.filter(ImageFilter.GaussianBlur(2.0))).astype(np.float32)
rng = np.random.default_rng(1)
print("| sigma_in (white, per RGB channel, 640x480) | temporal sigma after SVT-AV1 crf30 g2 (luma DN @96/128/160) | spatial (@128) | blk8 |")
for s in (0.0, 1.0, 2.0, 3.0, 4.0, 6.0):
    fr = [np.clip(base + rng.standard_normal(base.shape) * s, 0, 255).astype(np.uint8) for _ in range(16)]
    raw = b''.join(f.tobytes() for f in fr)
    enc = subprocess.run(['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s','640x480','-r','30','-i','-',
        '-c:v','libsvtav1','-preset','12','-crf','30','-g','2','-pix_fmt','yuv420p','t.mp4'], input=raw, timeout=300)
    dec = subprocess.run(['ffmpeg','-v','error','-i','t.mp4','-f','rawvideo','-pix_fmt','rgb24','-'], capture_output=True, timeout=300).stdout
    d = list(np.frombuffer(dec, np.uint8).reshape(-1, 480, 640, 3))
    pairs = [(d[i], d[i+2]) for i in range(0, len(d)-2, 2)]
    t = FM.temporal_noise(pairs); sp = FM.spatial_noise(d[:4]); b = FM.blockiness(d[:4])
    # input luma sigma for reference
    tin = FM.temporal_noise([(fr[i], fr[i+2]) for i in range(0, 14, 2)])
    print(f"| {s:.1f} (luma in {tin[128][0]:.2f}) | {t[96][0]:.2f}/{t[128][0]:.2f}/{t[160][0]:.2f} | {sp[128][0]:.2f} | {b:.3f} |")
