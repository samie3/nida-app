"""Call behaviour: wait-for-caller, barge-in, silence handling, provider fallback, key rotation."""

import asyncio

from fakes import FakeProviders, FakeRealtime, agent, make_engine, speak, wait_for

from voice_worker.engine.turns import State


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 10))


def test_waits_for_caller_before_greeting():
    async def scenario():
        fake = FakeProviders()
        engine, io, _ = make_engine(agent(wait_for_callee=True), fake)
        engine.turns.cfg.callee_greet_after_s = 0  # wait forever for this test
        await engine.start()
        await asyncio.sleep(0.2)
        assert io.played == [] and io.said() == []  # silent until the other side speaks
        assert engine.turns.state == State.WAITING_FOR_CALLEE
        await speak(engine)  # "ألو؟"
        await wait_for(lambda: io.said() == ["السلام عليكم، معك سارة."])
        await wait_for(lambda: engine.turns.state == State.LISTENING)
        assert io.played
        assert not [c for c in fake.calls if c[0] in ("stt", "llm")]  # the "hello" is not sent to the AI
        await engine.hang_up()

    run(scenario())


def test_greets_anyway_after_a_quiet_pickup():
    async def scenario():
        engine, io, _ = make_engine(agent(wait_for_callee=True), FakeProviders())
        engine.turns.cfg.callee_greet_after_s = 0.15
        await engine.start()
        await wait_for(lambda: io.said() == ["السلام عليكم، معك سارة."])
        await engine.hang_up()

    run(scenario())


def test_pipeline_turn_transcribes_answers_and_speaks():
    async def scenario():
        fake = FakeProviders(reply="السعر مية ريال. تبي أحجز لك؟")
        engine, io, _ = make_engine(agent(), fake)
        await engine.start()
        await wait_for(lambda: engine.turns.state == State.LISTENING)
        await speak(engine)
        await wait_for(lambda: len(io.said()) == 2)
        assert {"type": "transcript", "role": "user", "text": "كم السعر؟"} in io.events
        assert io.said()[1] == "السعر مية ريال. تبي أحجز لك؟"
        spoken = [c[3] for c in fake.calls if c[0] == "tts"]
        assert "السعر مية ريال." in spoken and "تبي أحجز لك؟" in spoken  # sentence by sentence
        await engine.hang_up()

    run(scenario())


def test_barge_in_stops_the_ai_immediately():
    async def scenario():
        fake = FakeProviders(tts_chunks=200, tts_delay=0.01)  # a long greeting
        engine, io, _ = make_engine(agent(), fake)
        await engine.start()
        await wait_for(lambda: len(io.played) >= 3)
        await engine.on_user_started()  # caller talks over the AI
        assert io.flushes == 1
        assert io.of("interrupted")
        assert engine.turns.state == State.USER_SPEAKING
        played = len(io.played)
        await asyncio.sleep(0.15)
        assert len(io.played) == played  # no more audio after the interruption
        await engine.hang_up()

    run(scenario())


def test_goodbye_is_not_interrupted():
    async def scenario():
        fake = FakeProviders(tts_chunks=30, tts_delay=0.005)
        engine, io, _ = make_engine(agent(), fake)
        await engine.start()
        await wait_for(lambda: engine.turns.state == State.LISTENING)
        await engine._handle(engine.turns.request_close())
        await wait_for(lambda: len(io.said()) == 2)
        await engine.on_user_started()
        assert io.flushes == 0
        await wait_for(lambda: io.hung_up)
        assert io.of("ended")[-1]["reason"] == "completed"

    run(scenario())


def test_silence_reprompts_then_says_goodbye_and_hangs_up():
    async def scenario():
        engine, io, _ = make_engine(agent(silence_timeout_s=0.15, max_silence_prompts=2), FakeProviders())
        await engine.start()
        await wait_for(lambda: io.hung_up, timeout=5)
        said = io.said()
        assert said[0] == "السلام عليكم، معك سارة."
        assert said[1] in ("ألو؟ معي؟", "تسمعني؟") and said[2] in ("ألو؟ معي؟", "تسمعني؟")
        assert "مع السلامة" in said[3]
        assert len(said) == 4
        assert io.of("ended")[-1]["reason"] == "completed"

    run(scenario())


def test_caller_reply_resets_the_silence_counter():
    async def scenario():
        engine, io, _ = make_engine(agent(silence_timeout_s=0.2, max_silence_prompts=1), FakeProviders())
        await engine.start()
        await wait_for(lambda: len(io.said()) == 2)  # greeting + one re-prompt
        await speak(engine)
        assert engine.turns.silence_prompts == 0
        await engine.hang_up()

    run(scenario())


def test_live_voice_unavailable_falls_back_to_pipeline():
    async def scenario():
        cfg = agent()
        cfg["voice"]["mode"] = "auto"
        fake = FakeProviders(realtime_fail=True)
        engine, io, _ = make_engine(cfg, fake)
        await engine.start()
        assert engine.mode == "pipeline"
        assert {"type": "mode", "mode": "pipeline", "reason": "realtime_unavailable"} in io.events
        await wait_for(lambda: io.said() == ["السلام عليكم، معك سارة."])  # still greets, through TTS
        await engine.hang_up()

    run(scenario())


def test_live_voice_dropping_mid_call_switches_to_pipeline():
    async def scenario():
        cfg = agent()
        cfg["voice"]["mode"] = "auto"
        session = FakeRealtime(drop_after_greeting=True)
        fake = FakeProviders(realtime_fail=False, realtime_session=session)
        engine, io, _ = make_engine(cfg, fake)
        await engine.start()
        assert io.of("mode")[0]["mode"] == "realtime"
        await wait_for(lambda: engine.mode == "pipeline")
        assert io.of("mode")[-1] == {"type": "mode", "mode": "pipeline", "reason": "realtime_dropped"}
        assert session.closed
        await speak(engine)  # the conversation goes on through STT -> LLM -> TTS
        await wait_for(lambda: any(c[0] == "llm" for c in fake.calls))
        await wait_for(lambda: io.said()[-1] == "أهلاً وسهلاً.")
        await engine.hang_up()

    run(scenario())


def test_realtime_text_message_goes_to_the_live_session():
    async def scenario():
        cfg = agent()
        cfg["voice"]["mode"] = "realtime"
        session = FakeRealtime()
        engine, io, _ = make_engine(cfg, FakeProviders(realtime_fail=False, realtime_session=session))
        await engine.start()
        await wait_for(lambda: len(session.sent_text) == 1)  # greeting instruction
        await engine.on_user_text("كم السعر؟")
        await wait_for(lambda: len(session.sent_text) == 2)
        assert session.sent_text[1] == "كم السعر؟"
        await engine.hang_up()
        assert session.closed

    run(scenario())


def test_primary_tts_failure_uses_next_provider():
    async def scenario():
        fake = FakeProviders(tts_fail={"cartesia"})
        engine, io, source = make_engine(agent(), fake)
        await engine.start()
        await wait_for(lambda: engine.turns.state == State.LISTENING)
        tts_calls = [c[1] for c in fake.calls if c[0] == "tts"]
        assert tts_calls[:2] == ["cartesia", "azure"]
        assert {"type": "fallback", "capability": "tts", "provider": "azure"} in io.events
        assert io.played
        assert {"provider": "cartesia", "key_id": "tts1", "capability": "tts", "ok": False} in source.reports
        await engine.hang_up()

    run(scenario())


def test_llm_key_rotation_on_rate_limit():
    async def scenario():
        fake = FakeProviders(llm_fail_keys={"LLM-KEY-1"})
        engine, io, source = make_engine(agent(), fake)
        await engine.start()
        await wait_for(lambda: engine.turns.state == State.LISTENING)
        await engine.on_user_text("مرحبا")
        await wait_for(lambda: len(io.said()) == 2)
        llm_keys = [c[2] for c in fake.calls if c[0] == "llm"]
        assert llm_keys == ["LLM-KEY-1", "LLM-KEY-2"]  # same provider, next key
        llm_reports = [r for r in source.reports if r["capability"] == "llm"]
        assert [(r["key_id"], r["ok"]) for r in llm_reports] == [("llm1", False), ("llm2", True)]
        assert "llm1" in source.cooling
        await engine.hang_up()

    run(scenario())


def test_everything_down_apologises_and_ends_politely():
    async def scenario():
        fake = FakeProviders(llm_fail_keys={"LLM-KEY-1", "LLM-KEY-2", "LLM-KEY-3"})
        engine, io, _ = make_engine(agent(), fake)
        await engine.start()
        await wait_for(lambda: engine.turns.state == State.LISTENING)
        await engine.on_user_text("مرحبا")
        await wait_for(lambda: io.hung_up)
        assert io.of("error")[-1]["code"] == "no_ai_provider"
        assert any("tts" == c[0] and "المعذرة" in c[3] for c in fake.calls)

    run(scenario())


def test_end_token_closes_the_call():
    async def scenario():
        fake = FakeProviders(reply="تمام، شكراً لك. مع السلامة! [END_CALL]")
        engine, io, _ = make_engine(agent(), fake)
        await engine.start()
        await wait_for(lambda: engine.turns.state == State.LISTENING)
        await engine.on_user_text("خلاص شكراً")
        await wait_for(lambda: io.hung_up)
        last = io.of("transcript")[-1]
        assert last["end_call"] is True and "[END_CALL]" not in last["text"]

    run(scenario())
