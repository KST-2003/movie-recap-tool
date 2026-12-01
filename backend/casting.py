"""Full-movie mode: give every character ONE voice for the whole film, so voices never change between scenes.

- the most talkative character (A) gets the voice the user picked, if the gender fits (or is unknown);
- every other character gets the next unused voice of their gender (female / male lists in voices.py);
- unknown gender takes whichever list has been used less; when a list is used up, voices are reused;
- user overrides (the editor's "Characters" panel) always win."""
import looks
import voices as V
import voxcpm_tts

DEFAULT_VOICE = "Kore"


def _gender_of(voice: str) -> str:
    if looks.is_look(voice):
        return looks.gender_of(voice)
    return "female" if voice in V.FEMALE else "male"


def characters_of(segments: list[dict]) -> list[dict]:
    """[{id, gender, age, desc, lines}] per character, for the casting request."""
    out: dict[str, dict] = {}
    for sg in segments:
        sid = sg.get("speaker") or "A"
        c = out.setdefault(sid, {"id": sid, "lines": 0, "gender": "unknown", "desc": "", "ages": {}})
        c["lines"] += 1
        age = sg.get("age") or "adult"
        c["ages"][age] = c["ages"].get(age, 0) + 1
        if sg.get("gender") in ("male", "female") and c["gender"] == "unknown":
            c["gender"] = sg["gender"]
        c["desc"] = c["desc"] or sg.get("voice_desc") or ""
    for c in out.values():
        ages = c.pop("ages")
        c["age"] = max(ages, key=ages.get)
    return list(out.values())


def llm_choice(segments: list[dict], skip: set | None = None) -> dict:
    """Ask Gemini (ONE text request) which voice suits each character. Any failure -> {} (the rules decide instead)."""
    try:
        import voice_tags
        chars = [c for c in characters_of(segments) if c["id"] not in (skip or set())]
        if len(chars) < 2:
            return {}
        picked = voice_tags.cast(chars)
        print("  voice matching (Gemini): " + ", ".join(f"{k}={v}" for k, v in picked.items()), flush=True)
        return picked
    except Exception as exc:
        print(f"  voice matching skipped ({str(exc)[:100]}); using the built-in rules", flush=True)
        return {}


def assign_voices(segments: list[dict], chosen_voice: str, overrides: dict | None = None, suggested: dict | None = None) -> dict:
    """Sets sg["voice"] on every segment and returns {speaker: {"voice", "gender", "lines"}} (A = most lines)."""
    if voxcpm_tts.is_narrator(chosen_voice):   # Voice set B: characters cast from the GPU narrators
        return _assign_narrators(segments, chosen_voice, overrides, suggested)
    overrides = {k: v for k, v in (overrides or {}).items() if looks.valid(v)}
    chosen = DEFAULT_VOICE if chosen_voice in (None, "", "su") else chosen_voice
    lines: dict[str, int] = {}
    gender: dict[str, str] = {}
    ages: dict[str, dict] = {}
    for sg in segments:
        a = ages.setdefault(sg.get("speaker") or "A", {})
        a[sg.get("age") or "adult"] = a.get(sg.get("age") or "adult", 0) + 1
    for sg in segments:
        sid = sg.get("speaker") or "A"
        sg["speaker"] = sid
        lines[sid] = lines.get(sid, 0) + 1
        if sg.get("gender") in ("male", "female"):
            gender.setdefault(sid, sg["gender"])
    order = sorted(lines, key=lambda s: (-lines[s], s))
    used: list[str] = []
    result: dict[str, dict] = {}
    for sid in order:
        g = gender.get(sid, "unknown")
        if sid in overrides:
            voice = overrides[sid]
        elif (not suggested or sid == order[0]) and chosen not in used and g in ("unknown", _gender_of(chosen)) and not any(
                r["voice"] == chosen for r in result.values()):
            voice = chosen
        else:
            if g == "unknown":
                g = "female" if sum(_gender_of(u) == "female" for u in used) <= sum(_gender_of(u) == "male" for u in used) else "male"
            pool = V.FEMALE if g == "female" else V.MALE
            sug = (suggested or {}).get(sid)
            age = max(ages.get(sid) or {"adult": 1}, key=lambda k: ages[sid][k])
            # first the voices that suit this character's age (an old man must not get a young man's voice), then any free one
            free = [v for v in V.AGE_VOICES.get((g, age), []) if v not in used and v != chosen] \
                or [v for v in pool if v not in used and v != chosen]
            voice = free[0] if free else pool[len([u for u in used if u in pool]) % len(pool)]
            # Gemini's pick wins when it is a free voice of the right gender (it may have been told nothing about gender: check)
            if sug and sug not in used and sug != chosen and (looks.is_look(sug) or gender.get(sid, "unknown") in ("unknown", _gender_of(sug))):
                voice = sug
        used.append(voice)
        result[sid] = {"voice": voice, "gender": gender.get(sid, _gender_of(voice) if sid in overrides else "unknown"),
                       "lines": lines[sid], "age": max(ages.get(sid) or {"adult": 1}, key=lambda k: ages[sid][k])}
    for sg in segments:
        sg["voice"] = result[sg["speaker"]]["voice"]
    return result


# Set B age voices (GPU looks cloned from Gemini, 2026-12-01): an old / child / teen character gets one of these before a narrator.
AGE_LOOKS = {("male", "elderly"): ["look:old_man", "look:wise_elder"], ("female", "elderly"): ["look:old_woman"],
             ("male", "child"): ["look:teen_boy"], ("female", "child"): ["look:child_girl", "look:teen_girl"],
             ("female", "young"): ["look:teen_girl"]}


def _assign_narrators(segments: list[dict], chosen: str, overrides: dict | None = None, suggested: dict | None = None) -> dict:
    """Voice set B (full movie on the GPU): the most talkative character gets the narrator the user picked (if the gender fits).
    Every other character: (1) Gemini's casting pick when it is a GPU character look (creature, animal, machine, baby), (2) an
    age look (old man, old woman, child, teen: AGE_LOOKS), (3) a free narrator of their gender, reused in turn when they run out.
    No emotion (the GPU voice has no delivery directions)."""
    overrides = {k: v for k, v in (overrides or {}).items() if voxcpm_tts.is_gpu_voice(v)}
    pools = {g: [i for i, n in voxcpm_tts.NARRATORS.items() if n[0] == g] for g in ("female", "male")}
    lines: dict[str, int] = {}
    gender: dict[str, str] = {}
    ages: dict[str, dict] = {}
    for sg in segments:
        sid = sg.get("speaker") or "A"
        sg["speaker"] = sid
        lines[sid] = lines.get(sid, 0) + 1
        a = ages.setdefault(sid, {})
        a[sg.get("age") or "adult"] = a.get(sg.get("age") or "adult", 0) + 1
        if sg.get("gender") in ("male", "female"):
            gender.setdefault(sid, sg["gender"])
    order = sorted(lines, key=lambda s: (-lines[s], s))
    chosen_g = voxcpm_tts.NARRATORS[chosen][0]
    used: list[str] = []
    result: dict[str, dict] = {}
    for sid in order:
        g = gender.get(sid, "unknown")
        age = max(ages[sid], key=lambda k: ages[sid][k])
        sug = (suggested or {}).get(sid)
        if sid in overrides:
            voice = overrides[sid]
        elif chosen not in used and g in ("unknown", chosen_g):
            voice = chosen
        elif voxcpm_tts.is_gpu_look(sug) and sug not in used:
            voice = sug                                   # Gemini judged it a creature / animal / machine / baby
        else:
            if g == "unknown":
                g = "female" if sum(voxcpm_tts.gender_of(u) == "female" for u in used) <= sum(voxcpm_tts.gender_of(u) == "male" for u in used) else "male"
            by_age = [v for v in AGE_LOOKS.get((g, age), []) if v not in used]
            pool = pools[g]
            free = [v for v in pool if v not in used]
            voice = by_age[0] if by_age else free[0] if free else pool[sum(u in pool for u in used) % len(pool)]
        used.append(voice)
        result[sid] = {"voice": voice, "gender": gender.get(sid, voxcpm_tts.gender_of(voice) or "unknown"), "lines": lines[sid],
                       "age": age}
    for sg in segments:
        sg["voice"] = result[sg["speaker"]]["voice"]
    return result
