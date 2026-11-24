import subprocess, sys, numpy as np, importlib
sys.path.insert(0, '/data/jane-hegemon/wt/era2-feed/scripts'); sys.path.insert(0, '/data/jane-hegemon/wt/era2-feed')
import feed_measure as FM
from veil import camera3 as C3, camera as C1
from PIL import Image, ImageFilter
def edges_scene(h=480, w=640):
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    img = np.full((h, w), 70.0, np.float32)
    rng = np.random.default_rng(3)
    for k in range(40):
        cx, cy, r = rng.uniform(40, w-40), rng.uniform(40, h-40), rng.uniform(12, 40)
        d = np.sqrt((x-cx)**2 + (y-cy)**2)
        cov = np.clip(r + 0.5 - d, 0, 1)
        v = rng.choice([30.0, 200.0, 140.0])
        img = img*(1-cov) + cov*v
    return np.repeat(np.clip(img, 0, 255)[..., None], 3, 2).astype(np.uint8)
def av1(fr):
    raw = b''.join(f.tobytes() for f in fr)
    subprocess.run(['ffmpeg','-v','quiet','-y','-f','rawvideo','-pix_fmt','rgb24','-s','640x480','-r','30','-i','-',
        '-c:v','libsvtav1','-svtav1-params','log-level=0','-preset','12','-crf','30','-g','2','-pix_fmt','yuv420p','t.mp4'], input=raw, timeout=300, capture_output=True)
    dec = subprocess.run(['ffmpeg','-v','error','-i','t.mp4','-f','rawvideo','-pix_fmt','rgb24','-'], capture_output=True, timeout=300).stdout
    return list(np.frombuffer(dec, np.uint8).reshape(-1, 480, 640, 3))
mode = sys.argv[1]
if mode == 'edge':
    sc = edges_scene()
    print('raw render', FM.edge_spread([sc], overshoot=True))
    print('v1', FM.edge_spread([C1.apply(sc, 'top', 'k', 1), C1.apply(sc, 'wrist_l', 'k', 1)], overshoot=True))
    for ls in (0.45, 0.55, 0.65):
        for sa in (0.3, 0.45, 0.6):
            C3.LENS_SIGMA, C3.SHARP_AMOUNT = ls, sa
            fr = [C3.apply(sc, 'top', 'k', i) for i in range(2)]
            print(ls, sa, FM.edge_spread(fr, overshoot=True))
if mode == 'noise':
    base = np.asarray(Image.open('/data/jane-hegemon/scratch/era2-feed/real/look/kite_top_chunk-000_file-000.png').convert('RGB').filter(ImageFilter.GaussianBlur(1.5)))
    for n in [float(v) for v in sys.argv[2:]]:
        C3.N_EFF = n
        fr = [C3.apply(base, 'top', 'k', i) for i in range(16)]
        print('gain', C3.exposure(C3._luts()[base])[0])
        t640 = FM.temporal_noise([(fr[i], fr[i+2]) for i in range(0, 14, 2)])
        d = av1(fr)
        t = FM.temporal_noise([(d[i], d[i+2]) for i in range(0, 14, 2)])
        print(f"N_EFF {n}: at 640 before AV1 {t640[96][0]:.2f}/{t640[128][0]:.2f}/{t640[160][0]:.2f}; after AV1 {t[96][0]:.2f}/{t[128][0]:.2f}/{t[160][0]:.2f}; blk8 {FM.blockiness(d[:4]):.3f}")
    fr = [C1.apply(base, 'top', 'k', i) for i in range(16)]
    t640 = FM.temporal_noise([(fr[i], fr[i+2]) for i in range(0, 14, 2)])
    d = av1(fr); t = FM.temporal_noise([(d[i], d[i+2]) for i in range(0, 14, 2)])
    print(f"v1: at 640 {t640[96][0]:.2f}/{t640[128][0]:.2f}/{t640[160][0]:.2f}; after AV1 {t[96][0]:.2f}/{t[128][0]:.2f}/{t[160][0]:.2f}; blk8 {FM.blockiness(d[:4]):.3f}")
