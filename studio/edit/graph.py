"""Construct an FFmpeg graph and input arguments for an edit plan."""


def make_graph(plan, keep, source, source_info, assets, duration, subtitle=None):
    width, height, fps = (source_info[k] for k in ("width", "height", "fps"))
    if not fps:
        fps = 30
    inputs = ["-i", str(source)]
    indexes = {}
    for key in ("intro", "outro", "logo", "bgm"):
        if key not in plan:
            continue
        indexes[key] = len(indexes) + 1
        if key == "logo":
            inputs.extend(["-loop", "1", "-framerate", f"{fps:.8g}"])
        elif key == "bgm" and plan[key]["loop"]:
            inputs.extend(["-stream_loop", "-1"])
        inputs.extend(["-i", plan[key]["path"]])

    filters = [f"[0:v]fps={fps:.8g},setsar=1,format=yuv420p[sourcev]"]
    if len(keep) > 1:
        filters.append(f"[sourcev]split={len(keep)}" + "".join(f"[sv{i}]" for i in range(len(keep))))
    normalize_audio = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
    sequence = []

    def clip(key):
        index = indexes[key]
        length = assets[key]["duration"]
        filters.append(f"[{index}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
                       f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps:.8g},"
                       f"format=yuv420p,trim=duration={length},setpts=PTS-STARTPTS[{key}v]")
        if assets[key]["has_audio"]:
            filters.append(f"[{index}:a]{normalize_audio},apad,atrim=duration={length},asetpts=PTS-STARTPTS[{key}a]")
        else:
            filters.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={length}[{key}a]")
        sequence.append(f"[{key}v][{key}a]")

    if "intro" in indexes:
        clip("intro")
    for i, row in enumerate(keep):
        start, end = row["start"], row["end"]
        length = end - start
        video_input = f"sv{i}" if len(keep) > 1 else "sourcev"
        filters.append(f"[{video_input}]trim=start={start:.6f}:end={end:.6f},setpts=PTS-STARTPTS[v{i}]")
        if source_info["has_audio"]:
            fade = min(plan["audio_crossfade_ms"] / 1000, length / 2)
            chain = (f"[0:a]atrim=start={start:.6f}:end={end:.6f},asetpts=PTS-STARTPTS,"
                     f"{normalize_audio},apad,atrim=duration={length:.6f}")
            if fade:
                chain += f",afade=t=in:d={fade:.6f},afade=t=out:st={length-fade:.6f}:d={fade:.6f}"
            filters.append(chain + f"[a{i}]")
        else:
            filters.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={length:.6f}[a{i}]")
        sequence.append(f"[v{i}][a{i}]")
    if "outro" in indexes:
        clip("outro")
    filters.append("".join(sequence) + f"concat=n={len(sequence)}:v=1:a=1[editv][edita]")
    video, audio = "editv", "edita"
    if subtitle:
        filters.append(f"[{video}]{subtitle}[subv]")
        video = "subv"
    if logo := plan.get("logo"):
        margin = round(logo["margin"])
        x = f"W-w-{margin}" if logo["position"].endswith("right") else str(margin)
        y = f"H-h-{margin}" if logo["position"].startswith("bottom") else str(margin)
        filters.append(f"[{indexes['logo']}:v]scale={max(1, round(width * logo['scale']))}:-1,"
                       f"format=rgba,colorchannelmixer=aa={logo['opacity']}[logo]")
        filters.append(f"[{video}][logo]overlay={x}:{y}:shortest=1[logov]")
        video = "logov"
    if bgm := plan.get("bgm"):
        length = duration if bgm["loop"] else min(duration, assets["bgm"]["duration"])
        fi, fo = (min(length, bgm[key]) for key in ("fade_in", "fade_out"))
        chain = (f"[{indexes['bgm']}:a]{normalize_audio},atrim=duration={length:.6f},"
                 f"asetpts=PTS-STARTPTS,volume={bgm['volume_db']}dB")
        if fi:
            chain += f",afade=t=in:d={fi:.6f}"
        if fo:
            chain += f",afade=t=out:st={length-fo:.6f}:d={fo:.6f}"
        filters.append(chain + f",apad,atrim=duration={duration:.6f}[music]")
        music = "music"
        if bgm["duck"] and bgm["duck_db"] < 0:
            filters.append("[edita]asplit[voice][side]")
            ratio = min(20, 1 + abs(bgm["duck_db"]) / 3)
            filters.append(f"[music][side]sidechaincompress=threshold=0.018:ratio={ratio:.6f}:"
                           "attack=20:release=250[ducked]")
            music, audio = "ducked", "voice"
        filters.append(f"[{audio}][{music}]amix=inputs=2:duration=first:normalize=0[mix]")
        audio = "mix"
    return inputs, ";\n".join(filters), video, audio
