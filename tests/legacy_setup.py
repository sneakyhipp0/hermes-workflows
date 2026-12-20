"""Test fixture: a richer setup than the generic built-in presets - a local model server (provider "mac-qwen" with a
model-switching gate), Codex and Claude Code - so scheduling, Claude Code relaying, the fallback rule and media runs
stay covered. Installed by load() in test_workflows_v2.py through the plugin's own settings and presets hooks."""
import yaml

LEGACY_SETTINGS = {
    "claude_code_host": "mac-qwen/qwen3.8-flash-next",
    "claude_code_rules": "Use model `opus` on the subscription (never an API key or paid extra usage).",
    "block_fallback": True,
    "step_effort": {"qwen3.8-flash-next": "medium"},
    "local_providers": ["mac-qwen"],
    "local_parallel": 6,
    "local_one_at_a_time": ["deepseek"],
    "local_model_groups": {"deepseek": "deepseek", "uncensored": "qwenu", "inkling": "inkling", "hy4": "hy4", "qwen": "qwen"},
    "media_skills": ["mac-image", "mac-video", "video-projects"],
}


def install(mod, monkeypatch):
    real = mod.wf_setting

    def setting(key, default, profile="default"):
        if key == "local_status_url":            # the fixture's gate lives next to the mac-qwen provider's API
            try:
                cfg = yaml.safe_load((mod.hermes_home() / "config.yaml").read_text(encoding="utf-8")) or {}
                api = ((cfg.get("providers") or {}).get("mac-qwen") or {}).get("api") or ""
                return api.rsplit("/v1", 1)[0] + "/gate/status" if api else default
            except Exception:
                return default
        if key in LEGACY_SETTINGS:
            return LEGACY_SETTINGS[key]
        return real(key, default, profile)

    monkeypatch.setattr(mod, "wf_setting", setting)
    monkeypatch.setattr(mod, "presets", lambda: legacy_presets(mod))
    mod.real_wf_setting = real


IMAGE_NOTES = (
    "Use the `mac-image` skill (load it with skill_view first and follow it): Z-Image-Turbo for new pictures, "
    "Qwen-Image-2.1 with --ref when the task gives reference pictures or asks for an edit. Pass --output-dir set to the "
    "output folder. Use the skill's default size unless the task gives one, one picture unless the task says how many, "
    "and a random seed; note each file's prompt and seed. If the task names a video project or saved character, use "
    "the `video-projects` skill for the character's fixed look and reference sheet. Pictures take seconds to a couple "
    "of minutes, so ordinary terminal calls (timeout 600) are fine. Report each picture as a FILE line.")
CLIP_NOTES = (
    "Use the `mac-video` skill (load it with skill_view first and follow its prompt-writing rules). First make the "
    "start still with the `mac-image` skill at exactly 1600x896 in the output folder (with --ref when the task gives "
    "reference pictures; compare likeness yourself before rendering), then render the clip from it with mac-video's "
    "`generate_video.py --image <still> --out <output folder>` (run it from the skill's scripts folder). A clip takes "
    "about 8 minutes per 5 seconds, so start the render with the job helper and wait until JOB FINISHED. Report the "
    "start still and the clip as FILE lines with the prompt, sound line and seed. Skip the still only when the task "
    "asks for a clip from text alone. In a fix round: a new take is generate_video.py with a new --seed (or an "
    "adjusted prompt or still), never a re-run of the same command.")
KEYFRAME_NOTES = (
    "Use the `video-projects` skill (load it with skill_view first and follow it). This is PART 1 of 2: plan the video "
    "and render KEYFRAME OPTIONS only. Never render video in this part and never pick options yourself - the owner "
    "picks them when approving. 1) Find or create the project the task names (`project new` / `project set` with a "
    "medium and style; the owner's default medium is photorealistic). 2) Every character must already have an approved "
    "sheet (`cast list`); if one is missing, stop with `STATUS: BLOCKED - <name> needs a character sheet first` so the "
    "owner can create it. 3) Plan the shots (each starts on a keyframe or continues the previous shot) and render 2 "
    "options per keyframe with `keyframe new ... --options 2` (use --cast and --like as the skill says; about 1-2 "
    "minutes per option, so use terminal timeout 1200 or the job helper). 4) Add the planned shots with `shot add`. "
    "Report every option image as a FILE line, each preceded by a line naming its keyframe and option number, then "
    "the shot list. In a fix round: re-render keyframe options only (`keyframe more`), still never video.")
KEYFRAME_REVIEW_NOTES = (
    "These are keyframe OPTIONS for the owner to choose from. For each keyframe, open its options and judge whether at "
    "least one is usable: the right characters with faces and outfits matching their sheets (in the project's or the "
    "library's cast folders under Videos\\mac-video), the right framing and setting, weather clearly visible. "
    "Recommend one option per keyframe, by number. Ask for changes only when a keyframe has no usable option or the "
    "shot plan does not fit the task.")
RENDER_NOTES = (
    "Use the `video-projects` skill (load it with skill_view first). This is PART 2: the owner approved the keyframes "
    "(see OWNER APPROVAL in the task). 1) Apply the owner's picks with `keyframe pick`, and any shot changes they asked "
    "for with `shot set` / `shot add` / `shot remove`. Where the owner gave no pick for a keyframe, use the option part "
    "1's reviewer recommended and say so. 2) Render with `vp.py render \"<project>\"` through the job helper (start, "
    "then wait until JOB FINISHED; about 8 minutes per 5-second shot). 3) Report the final video and each shot clip as "
    "FILE lines. In a fix round: re-render only the flagged shots with `render --reroll sN` (or `shot set` then "
    "`render`), through the job helper.")


def legacy_presets(mod) -> list[dict]:
    step, CLAUDE_CODE = mod.step, mod.CLAUDE_CODE
    """The presets these tests were written against: a local model server (provider mac-qwen) for builds and
    checks, Codex for reviews, Claude Code driven from the local server, and pictures/video through local skills."""
    qwen, deepseek, codex = "mac-qwen/qwen3.8-flash-next", "mac-qwen/DeepSeek-V4.1-Flash", "openai-codex/gpt-6-astra-900k"
    m = "media"
    return [
        {"id": "mac-qwen-development", "name": "Qwen Build Loop",
         "description": "Qwen builds and tests on the Mac; Claude Code reviews (required); once it passes, DeepSeek "
                        "gives a second opinion as the final check; Qwen fixes what they find.",
         "steps": [step("implement", qwen), step("test", qwen),
                   step("review", CLAUDE_CODE, True, "Claude Code review"),
                   step("review", deepseek, False, "DeepSeek second opinion")],
         "fixer": qwen, "max_rounds": 3, "preset": True, "accept_turn": True},
        {"id": "quick-fix", "name": "Quick Fix",
         "description": "Small changes: Qwen implements and tests, Codex reviews.",
         "steps": [step("implement", qwen), step("test", qwen), step("review", codex, True, "Codex review")],
         "fixer": qwen, "max_rounds": 1, "preset": True},
        {"id": "ui-ux", "name": "UI / UX",
         "description": "Claude Code designs and builds; Codex reviews UI work Claude wrote (owner rule).",
         "steps": [step("implement", CLAUDE_CODE, True, "Claude Code implements"), step("test", qwen),
                   step("review", codex, True, "Codex review")],
         "fixer": CLAUDE_CODE, "max_rounds": 2, "preset": True},
        {"id": "image-set", "name": "Pictures: Make & Review", "mode": m, "since": 2,
         "description": "Pictures on the local server: Codex makes them, Qwen checks the files, Claude Code looks at "
                        "each one and sends back what needs re-rendering.",
         "steps": [step("implement", codex, True, "Create images", IMAGE_NOTES, m), step("test", qwen, mode=m),
                   step("review", CLAUDE_CODE, True, "Claude Code looks and judges", mode=m)],
         "fixer": codex, "max_rounds": 2, "preset": True},
        {"id": "video-clip", "name": "Video: Single 5-sec Clip", "mode": m, "mac_render": True, "since": 2,
         "description": "A ~5 s clip with sound (LTX-2.5 on the Mac, about 8 min a take): Codex makes a start still and "
                        "the clip, checks the file, Claude Code judges its frames. Qwen steps wait while it renders.",
         "steps": [step("implement", codex, True, "Create clip", CLIP_NOTES, m), step("test", codex, mode=m),
                   step("review", CLAUDE_CODE, True, "Claude Code looks and judges", mode=m)],
         "fixer": codex, "max_rounds": 1, "preset": True},
        {"id": "project-video", "name": "Video: Character Story (1 of 2, Keyframes)", "mode": m, "approve": True, "next": "project-video-render",
         "since": 2,
         "description": "A multi-shot video with your saved characters. Part 1 renders keyframe options and "
                        "has them judged, then waits for you to pick; approving starts part 2 (the render).",
         "steps": [step("implement", codex, True, "Create keyframes", KEYFRAME_NOTES, m), step("test", qwen, mode=m),
                   step("review", CLAUDE_CODE, True, "Claude Code judges the keyframes", KEYFRAME_REVIEW_NOTES, m)],
         "fixer": codex, "max_rounds": 2, "preset": True},
        {"id": "project-video-render", "name": "Video: Character Story (2 of 2, Render)", "mode": m, "mac_render": True,
         "part_of": "project-video", "since": 2,
         "description": "Part 2 of Video: Character Story, started when you approve the keyframes: renders "
                        "the shots and the final video, checks the files and has the frames judged.",
         "steps": [step("implement", codex, True, "Render shots", RENDER_NOTES, m), step("test", codex, mode=m),
                   step("review", CLAUDE_CODE, True, "Claude Code looks and judges", mode=m)],
         "fixer": codex, "max_rounds": 1, "preset": True},
    ]


