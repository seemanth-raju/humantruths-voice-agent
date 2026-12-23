"""Make an offline browser replay and optional MP4 visualization from a recorded simulation.

The visualization is generated from actual recorded PCM and transcript events, not a live browser screen capture.
"""
import argparse
import base64
import json
import math
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

RATE = 16000
BIN = 0.1


def load_session(directory):
    directory = Path(directory)
    report = json.loads((directory / "report.json").read_text())
    record = json.loads((directory / "interview.json").read_text())
    with wave.open(str(directory / "call.wav"), "rb") as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (2, 2, RATE):
            raise ValueError("Expected 16 kHz stereo PCM16 recording")
        pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").reshape(-1, 2).copy()
    size = int(RATE * BIN)
    padded = np.pad(pcm, ((0, (-len(pcm)) % size), (0, 0)))
    rms = np.sqrt(np.mean(padded.reshape(-1, size, 2).astype(np.float32)**2, axis=1))
    levels = np.minimum(1, rms / 3200)
    speakers = [x for x in record["transcript"] if x["role"] == "assistant"]
    events = []

    def bot_start(after, until):
        i0, i1 = max(0, int(after/BIN)), min(len(rms), math.ceil(until/BIN))
        indices = np.flatnonzero(rms[i0:i1, 1] > 100)
        return round((i0+int(indices[0]))*BIN, 2) if len(indices) else None

    turns = report.get("turns", [])
    first = turns[0]["input_start_ms"] / 1000 if turns else len(pcm)/RATE
    start = bot_start(0, first)
    if speakers and start is not None:
        events.append({"t": start, "role": "Interviewer", "text": speakers[0]["text"], "language": speakers[0].get("language"),
                       "delivery": speakers[0].get("delivery")})
    for i, turn in enumerate(turns):
        t = turn["input_start_ms"] / 1000
        recognized = turn.get("recognized", [])
        # The text appears when the provider actually returned it, not at speech onset.
        for segment in recognized:
            events.append({"t": segment["at_ms"]/1000, "role": "Participant", "text": segment["text"], "language": segment.get("language"), "delivery": "STT final"})
        after = max([t]+[x["at_ms"]/1000 for x in recognized])
        until = turns[i+1]["input_start_ms"]/1000 if i+1 < len(turns) else len(pcm)/RATE
        start = bot_start(after, until)
        if i+1 < len(speakers) and start is not None:
            bot = speakers[i+1]
            events.append({"t": start, "role": "Interviewer", "text": bot["text"], "language": bot.get("language"), "delivery": bot.get("delivery")})
    if report.get("interruptions") and report.get("output_interruptions"):
        events.append({"t": report["output_interruptions"][0]["at_ms"]/1000, "role": "Event", "text": "Barge-in detected · greeting interrupted", "delivery": "Recorded interruption"})
    events.sort(key=lambda e: e["t"])
    data = {"duration": len(pcm)/RATE, "levels": np.round(levels, 3).tolist(), "events": events,
            "status": report.get("actual_status", "unknown"), "passed": report.get("passed", False),
            "turns": len(turns), "matched": sum(t.get("state_match", False) for t in turns),
            "interruptions": len(report.get("interruptions", [])), "bin": BIN,
            "title": directory.name.replace("-", " ").title(),
            "note": "Synthetic participant · real speech providers · recorded server-side PCM; not browser playout"}
    return data, pcm


HTML = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>HumanTruths | Interview replay</title><style>
:root{font-family:Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#e7ecef;background:#10171d;--muted:#98a8b5;--line:#31404a;--mint:#7ce0c4;--blue:#85b7ef}*{box-sizing:border-box}body{margin:0}header{height:68px;padding:18px 4vw;border-bottom:1px solid var(--line);display:flex;align-items:center;justify-content:space-between;font-size:15px}header strong{font-size:20px;letter-spacing:-.5px}header span{color:var(--muted)}main{max-width:1250px;margin:0 auto;padding:32px 28px;display:grid;gap:20px;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr)}h1{font-size:27px;letter-spacing:-.7px;margin:0 0 6px}h2{font-size:15px;margin:0 0 16px}p{margin:0;color:var(--muted);font-size:13px;line-height:1.5}.panel{background:#18232b;border:1px solid var(--line);border-radius:14px;padding:20px}.intro{grid-column:1/-1;display:flex;gap:24px;align-items:center;justify-content:space-between}.status{font-size:12px;color:var(--mint);background:#223e38;padding:7px 11px;border-radius:8px}.left{display:flex;flex-direction:column;gap:16px}.tiles{display:grid;grid-template-columns:1fr 1fr;gap:12px}.tile{background:#111b22;border:1px solid var(--line);padding:20px 12px;text-align:center;border-radius:11px;transition:border .12s}.tile.active.agent{border-color:var(--mint)}.tile.active.person{border-color:var(--blue)}.avatar{display:grid;place-items:center;margin:8px auto 15px;width:74px;height:74px;border-radius:50%;font-size:25px;font-weight:650;background:#253d43;color:var(--mint)}.person .avatar{background:#26384c;color:var(--blue)}.tile strong{display:block;font-size:15px}.tile small{display:block;margin-top:7px;color:var(--muted);font-size:12px}.wave{width:100%;height:140px;margin:12px 0 4px}audio{width:100%;margin:15px 0 0}.timing{display:flex;justify-content:space-between;align-items:center;font-size:12px;color:var(--muted)}.transcript{overflow:hidden;min-height:380px;max-height:590px;display:flex;flex-direction:column}.messages{overflow:auto;flex:1;display:flex;flex-direction:column;gap:13px;padding-right:4px}.msg{border-left:2px solid var(--mint);padding:2px 12px}.msg.person{border-color:var(--blue)}.msg.event{border-color:#f4b674;color:#f4b674}.msg .name{font-size:11px;color:var(--muted);display:flex;gap:8px;justify-content:space-between;margin-bottom:5px}.msg .text{font-size:14px;line-height:1.55;white-space:pre-wrap}.metrics{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}.metric{padding:12px;background:#111b22;border-radius:10px}.metric b{font-size:23px;display:block;margin-top:6px}.metric span{font-size:11px;color:var(--muted)}.footer{grid-column:1/-1;color:var(--muted);font-size:12px;line-height:1.5}@media(max-width:800px){main{grid-template-columns:1fr;padding:18px}.intro{display:block}.status{display:inline-block;margin-top:10px}.transcript{min-height:350px}.tiles{gap:8px}.tile{padding:12px 6px}}
</style><header><strong>HumanTruths <span> / Interview replay</span></strong><span>Recorded simulation</span></header><main><div class="intro"><div><h1 id="title"></h1><p>Lingala / French / English voice interview · recorded session</p></div><div class="status" id="status"></div></div><section class="left"><div class="panel"><h2>Conversation audio</h2><div class="tiles"><div class="tile agent" id="agent"><div class="avatar">AI</div><strong>Interviewer</strong><small id="agentState">Ready</small></div><div class="tile person" id="person"><div class="avatar">P</div><strong>Participant</strong><small id="personState">Synthetic test voice</small></div></div><canvas class="wave" id="wave" width="720" height="140"></canvas><div class="timing"><span id="clock">00:00</span><span id="total"></span></div><audio id="audio" controls preload="auto" src="AUDIO_SOURCE"></audio></div><div class="panel metrics"><div class="metric"><span>State transitions</span><b id="matches"></b></div><div class="metric"><span>Interruptions</span><b id="bars"></b></div><div class="metric"><span>Duration</span><b id="dur"></b></div></div></section><section class="panel transcript"><h2>Conversation transcript</h2><div class="messages" id="messages"><p id="waiting">Play the recording to follow the transcript.</p></div></section><div class="footer">Synthetic participant · real streaming STT/TTS · recorded server-side audio. Transcript text appears at recorded STT times; assistant captions are generated prompts aligned approximately to PCM activity; interrupted prompts may contain words not played. This is a replay, not a live browser call.</div></main><script>
const data=SESSION_DATA;const audio=document.getElementById('audio'), msgs=document.getElementById('messages'), ctx=document.getElementById('wave').getContext('2d');const $=id=>document.getElementById(id);function fmt(t){return Math.floor(t/60).toString().padStart(2,'0')+':'+Math.floor(t%60).toString().padStart(2,'0')}$('title').textContent=data.title;$('status').textContent=data.status.replaceAll('_',' ')+' · '+(data.passed?'state checks passed':'review needed');$('matches').textContent=data.matched+'/'+data.turns;$('bars').textContent=data.interruptions;$('dur').textContent=fmt(data.duration);$('total').textContent=fmt(data.duration);let last=-1;
function draw(){const t=audio.currentTime,bin=Math.min(data.levels.length-1,Math.floor(t/data.bin));$('clock').textContent=fmt(t);const l=data.levels[bin]||[0,0], playing=!audio.paused&&!audio.ended;const pa=playing&&l[0]>.028,ag=playing&&l[1]>.028;for(const [id,a] of [['agent',ag],['person',pa]])$(id).classList.toggle('active',a);$('agentState').textContent=ag?'Speaking':playing?'Listening':'Paused';$('personState').textContent=pa?'Speaking':playing?'Listening':'Synthetic test voice';ctx.clearRect(0,0,720,140);ctx.lineWidth=1;ctx.strokeStyle='#31404a';for(const y of [38,103]){ctx.beginPath();ctx.moveTo(0,y);ctx.lineTo(720,y);ctx.stroke()}for(let j=-45;j<=45;j++){let b=data.levels[bin+j];if(!b)continue;let x=(j+45)*8;for(let ch=0;ch<2;ch++){const y=ch===0?103:38,h=Math.max(1,b[ch]*29);ctx.fillStyle=ch===0?'#85b7ef':'#7ce0c4';ctx.globalAlpha=j>0?.28:.95;ctx.fillRect(x,y-h,4,h*2)}}ctx.globalAlpha=1;ctx.strokeStyle='#f4f7fa';ctx.beginPath();ctx.moveTo(360,4);ctx.lineTo(360,136);ctx.stroke();let current=data.events.findLastIndex(e=>e.t<=t);if(current!==last){last=current;msgs.replaceChildren();if(current<0){const p=document.createElement('p');p.textContent='Waiting for speech…';msgs.append(p)}for(const e of data.events.slice(0,current+1)){const d=document.createElement('div');d.className='msg '+(e.role==='Participant'?'person':e.role==='Event'?'event':'');const n=document.createElement('div');n.className='name';n.textContent=e.role+(e.language?' · '+e.language.toUpperCase():'')+' · '+fmt(e.t)+(e.delivery==='interrupted'?' · generated prompt interrupted':'');const v=document.createElement('div');v.className='text';v.textContent=e.text;d.append(n,v);msgs.append(d)}msgs.scrollTop=msgs.scrollHeight}requestAnimationFrame(draw)}draw();</script></html>'''


def render_html(directory, data, path):
    audio = base64.b64encode((Path(directory)/"call.wav").read_bytes()).decode()
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    path.write_text(HTML.replace("SESSION_DATA", payload).replace("AUDIO_SOURCE", "data:audio/wav;base64,"+audio), encoding="utf-8")


def font(size, bold=False):
    choices = ["/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Helvetica.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
    for p in choices:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def wrap(draw,text,f,width):
    lines=[]; line=""
    for word in text.split():
        test=(line+" "+word).strip()
        if draw.textlength(test,font=f)>width and line:
            lines.append(line);line=word
        else:line=test
    if line:lines.append(line)
    return lines


def frame_image(data,t):
    im=Image.new("RGB",(1280,720),"#10171d");d=ImageDraw.Draw(im)
    def text(x,y,s,size=16,fill="#e7ecef",bold=False):d.text((x,y),str(s),font=font(size,bold),fill=fill)
    def panel(box,fill="#18232b",outline="#31404a"):d.rounded_rectangle(box,radius=14,fill=fill,outline=outline,width=1)
    def fmt(v):return f"{int(v)//60:02}:{int(v)%60:02}"
    mint,blue,muted="#7ce0c4","#85b7ef","#98a8b5"
    text(32,22,"HumanTruths",24,bold=True);text(210,27,"/ Interview replay",18,muted);text(1010,28,"RECORDED SIMULATION",14,muted,True)
    d.line((0,70,1280,70),fill="#31404a");text(32,89,data['title'],30,bold=True);text(34,130,"Synthetic participant · live STT and TTS",15,muted)
    panel((1018,84,1248,132),"#223e38");text(1034,98,data['status'].replace('_',' ').title()+" · "+("Passed" if data['passed'] else "Review"),17,mint,True)
    panel((32,166,702,584));panel((720,166,1248,642));text(51,186,"Conversation audio",17,bold=True);text(740,186,"Conversation transcript",17,bold=True)
    bin=min(len(data['levels'])-1,int(t/data['bin']));levels=data['levels'][bin] if bin>=0 else [0,0]
    for x,label,initial,ch,color in [(52,"Interviewer","AI",1,mint),(376,"Participant","P",0,blue)]:
        active=levels[ch]>.028;panel((x,224,x+306,420),"#111b22",color if active else "#31404a")
        d.ellipse((x+116,242,x+190,316),fill="#253d43" if ch else "#26384c");text(x+153-(15 if ch else 9),264,initial,24,color,True)
        text(x+18,335,label,19,bold=True);text(x+18,367,"Speaking" if active else "Listening",16,color if active else muted)
    for ch,y,c in [(1,456,mint),(0,506,blue)]:
        d.line((52,y,682,y),fill="#31404a")
        for j in range(-52,53):
            idx=bin+j
            if 0<=idx<len(data['levels']):
                h=max(1,data['levels'][idx][ch]*22);x=367+j*6
                d.rectangle((x,y-h,x+3,y+h),fill=c if j<=0 else "#395461")
    d.line((367,431,367,532),fill="#f4f7fa",width=1);text(52,546,fmt(t),15,muted);text(620,546,fmt(data['duration']),15,muted)
    panel((32,598,702,642));text(49,611,f"State transitions  {data['matched']}/{data['turns']}     ·     Interruptions  {data['interruptions']}     ·     Duration  {fmt(data['duration'])}",16,muted)
    messages=[e for e in data['events'] if e['t']<=t]
    y=625
    for e in reversed(messages):
        f=font(17);lines=wrap(d,e['text'],f,477);lines=lines[:9];height=23+len(lines)*22+13
        if y-height<221:break
        y-=height;color=blue if e['role']=='Participant' else '#f4b674' if e['role']=='Event' else mint
        d.line((740,y,740,y+height-8),fill=color,width=3);text(751,y,e['role']+(' · '+e.get('language','').upper() if e.get('language') else '')+' · '+fmt(e['t'])+(' · interrupted prompt' if e.get('delivery')=='interrupted' else ''),13,muted)
        for i,line in enumerate(lines):text(751,y+22+i*22,line,17)
    if not messages:text(740,235,"Waiting for recorded speech…",16,muted)
    d.rounded_rectangle((32,661,1248,666),radius=3,fill="#31404a");d.rounded_rectangle((32,661,32+int(1216*min(1,t/data['duration'])),666),radius=3,fill=mint)
    text(32,683,"Visualization of synthetic recorded audio — not a live human or browser screen capture.",14,muted)
    return np.asarray(im)


def render_video(data,pcm,path):
    import av
    fps=10; frames=math.ceil(len(pcm)/RATE*fps)
    with av.open(str(path),"w") as container:
        video=container.add_stream("libx264",rate=fps);video.width=1280;video.height=720;video.pix_fmt="yuv420p";video.options={"preset":"veryfast","crf":"24"}
        audio=container.add_stream("aac",rate=RATE);audio.layout="stereo";audio.bit_rate=64000
        for i in range(frames):
            frame=av.VideoFrame.from_ndarray(frame_image(data,i/fps),format="rgb24");frame.pts=i
            for packet in video.encode(frame):container.mux(packet)
            start,end=i*RATE//fps,min(len(pcm),(i+1)*RATE//fps)
            af=av.AudioFrame.from_ndarray(pcm[start:end].reshape(1,-1),format="s16",layout="stereo");af.sample_rate=RATE;af.pts=start
            for packet in audio.encode(af):container.mux(packet)
        for packet in video.encode():container.mux(packet)
        for packet in audio.encode():container.mux(packet)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('directory',type=Path);parser.add_argument('--video',action='store_true');args=parser.parse_args()
    data,pcm=load_session(args.directory);render_html(args.directory,data,args.directory/'replay.html');print(f"Replay: {args.directory/'replay.html'}",flush=True)
    if args.video:
        render_video(data,pcm,args.directory/'visualization.mp4');print(f"Video: {args.directory/'visualization.mp4'}",flush=True)

if __name__=='__main__':main()
