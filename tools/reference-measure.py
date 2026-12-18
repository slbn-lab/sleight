import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np

root = Path(sys.argv[1])
sr = 44100

def read(path):
    meta = json.loads(subprocess.check_output(["ffprobe","-v","error","-select_streams","a:0","-show_entries","stream=sample_rate,channels","-of","json",str(path)]))["streams"][0]
    assert int(meta["sample_rate"]) == sr and meta["channels"] == 2, meta
    raw = subprocess.check_output(["ffmpeg","-v","error","-i",str(path),"-f","f32le","-"])
    return np.frombuffer(raw, "<f4").reshape(-1, 2).astype("float64")[:8*sr]

def db(values):
    rms = np.sqrt(np.mean(np.square(values)))
    return round(float(20*np.log10(rms)), 3) if rms else None

def window(x, first, last): return x[round(first*sr):round(last*sr)]

audio={path.stem:read(path) for path in sorted((root/"renders").glob("*.wav"))}
fixture=read(root/"fixture.wav")
assert set(audio) == {"dry","micro","wider","micro-wider","micro-wider-repeat","wider-micro"}
assert all(len(a)==8*sr for a in audio.values())
first = audio["micro-wider"]
repeat = audio["micro-wider-repeat"]
reverse = audio["wider-micro"]
dry = audio["dry"]
result={"sample_rate":sr,"channels":2,"frames":len(dry),
 "dry_fixture_null_dbfs":db(dry-fixture), "order_repeat_null_dbfs":db(first-repeat),
 "order_null_dbfs":db(first-reverse), "order_a_rms_dbfs":db(first), "order_b_rms_dbfs":db(reverse)}
gain=10**((db(first)-db(reverse))/20)
result["order_b_level_match_gain_db"]=round(20*math.log10(gain),3)
result["matched_order_null_dbfs"]=db(first-gain*reverse)
result["mono_fold_down"]={}
for label in ("dry","wider","micro","micro-wider","wider-micro"):
    audio_data=audio[label]
    results={}
    for name, t in (("mono_70_hz",2),("mono_800_hz",3),("opposed_800_hz",4),("split_440_660_hz",5)):
        x=window(audio_data,t+.25,t+.75)
        y=window(dry,t+.25,t+.75)
        results[name]={"mid_dbfs": db(x.mean(axis=1)),"side_dbfs": db((x[:,0]-x[:,1])/2),"mid_vs_dry_null_dbfs": db((x-y).mean(axis=1))}
    mono_impulse=window(audio_data,.24,.60)
    left=window(audio_data,.74,1.05)
    results["mono_impulse"]={"peak_offset_samples": int(np.argmax(np.max(np.abs(mono_impulse),axis=1)))-441, "peak_left": float(abs(mono_impulse[:,0]).max()),"peak_right": float(abs(mono_impulse[:,1]).max()),"tail_30_250_ms_dbfs": db(window(audio_data,.28,.50))}
    results["left_impulse"]={"left_peak": float(abs(left[:,0]).max()),"right_peak": float(abs(left[:,1]).max())}
    result["mono_fold_down"][label]=results
print(json.dumps(result,indent=2))
