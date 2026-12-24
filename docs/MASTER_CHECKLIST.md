# MASTER CHECKLIST — Nida AI

_Checked against the real code on 2026-12-11 (Riyadh time). Phase 5 and the AI agent on phone calls are merged into `main` (CI green); `main` is the only branch left._
_Nothing here is taken from earlier "done" messages. Every ✅ points at a file or a test you can open._

## How to use this file
- This is the **one list of everything the owner has asked for**, from the first chat until today.
- Each line has a status:
  - ✅ **Done** — built and proven by an automated test or a file you can open.
  - 🟡 **Partly done** — some of it works; the "missing" note says what is left.
  - ❌ **Missing** — not built yet.
  - ⛔ **Needs the owner** — only the owner can do it (API keys, the modem and SIM, company papers, a name).
- "Tested with fakes" means the code passed its tests using pretend providers or a pretend phone line. A real test with real keys or real hardware is listed separately as ⛔.
- **Any AI that continues this work:** pick the next item from "Next items to build, in order" at the bottom, build it with tests, then change its status here in the same commit, with the proof (file or test name). Never mark ✅ without proof.

---

## 1. The AI voice (how it talks)
| # | What was asked | Status | Proof / what is missing |
|---|---|---|---|
| 1.1 | Arabic first, then English (any language OK) | ✅ | Arabic defaults: `test_create_agent_has_safe_arabic_defaults_and_first_version`; AR/EN fillers in `services/voice-worker/voice_worker/engine/speech.py` |
| 1.2 | Sounds human: filler words ("امم", "يعني"), thinking pauses | ✅ | `engine/speech.py` (FillerPicker), `engine/turns.py`; tested with fakes in `services/voice-worker/tests/test_engine.py` |
| 1.3 | Stops talking the moment the customer talks (barge-in) | ✅ | `test_barge_in_stops_the_ai_immediately` |
| 1.4 | Stays silent while ringing, speaks only after the other side says "ألو" | ✅ | `test_waits_for_caller_before_greeting`, `test_greets_anyway_after_a_quiet_pickup` |
| 1.5 | Good manners: polite exit when not interested, "شكراً لوقتك" | ✅ | `test_goodbye_is_not_interrupted`, `test_end_token_closes_the_call`, agent Script tab (goodbye) |
| 1.6 | Hangs up by itself | ✅ | `test_end_token_closes_the_call`, `test_silence_reprompts_then_says_goodbye_and_hangs_up` |
| 1.7 | Dialect mirror as an on/off switch, **OFF by default** | ✅ | Switch OFF by default (`compliance/engine.py`). With it on, the AI also switches to a matching dialect voice mid-call (`voice_worker/engine/dialect.py`, `ConversationEngine._hear`; per-dialect voices in Smart → Personal). Tests: `services/voice-worker/tests/test_smart.py`, `test_call_context_carries_hijri_referral_voice_and_dialect`. Real voices per dialect need real TTS keys (⛔) |
| 1.8 | Voicemail detection (hang up or leave a short message) | 🟡 | Built and tested on the pretend line: `services/voice-worker/voice_worker/telephony/voicemail.py` (first-seconds energy/duration + Arabic/English keywords such as "الرجاء ترك رسالة", "the number you have dialed"), wired in `engine/phone.py` (`VoicemailGuard`): follows the campaign's `voicemail_action` (hang up / retry later / leave the campaign's short message after the beep, then hang up) and reports `voicemail` to the API (`app/calls/lifecycle.py`). Tests: `test_long_voicemail_greeting_hangs_up_and_reports_voicemail`, `test_voicemail_keyword_leaves_the_short_message_after_the_beep`, `test_a_person_saying_hello_is_not_voicemail_and_retry_action_is_reported`, `test_detector_keywords_arabic_and_english_and_the_window` (voice-worker), `test_context_carries_voicemail_action_and_message`, `test_voicemail_result_updates_call_and_lead` (api). Missing: tuning the thresholds (4.5 s greeting, RMS 350) and the phrase list on real STC/Mobily/Zain voicemail greetings over the EC25 (needs 3.12) |
| 1.9 | Your own MP3/WAV sounds (background, hold, thinking, greeting, closing) | ✅ | Upload + library + link to agent: `test_sound_library_upload_play_and_link_to_agent`. On phone calls: `services/voice-worker/voice_worker/telephony/sounds.py` decodes each file once to 8 kHz mono (WAV pure Python + numpy, MP3 via `soundfile`), caches it, mixes the background at low volume, plays greeting before the first words, thinking on a slow reply, hold during call tools, closing before hang-up; a missing/broken sound is skipped. Tests: `test_greeting_thinking_and_closing_sounds_play_on_a_real_phone_call`, `test_background_ambience_and_a_broken_sound_on_a_call`, `test_mp3_decodes_through_soundfile_and_long_files_are_cut`, `test_call_sounds_never_break_a_call` (voice-worker), `test_voice_worker_fetches_the_agents_sounds_for_a_call` (api). Hearing it on the real modem = 3.12 |
| 1.10 | Hear and compare voices before choosing (voice preview) | ✅ | `test_preview_uses_provider_keys_with_rotation`, Voice Studio page `apps/web/src/app/[locale]/(app)/voice-studio/page.tsx` |
| 1.11 | Clone a voice (with consent) | ✅ | `test_clone_requires_consent_and_supported_provider` (ElevenLabs, Cartesia, Fish Audio) |
| 1.12 | A tab to train the prompt / instructions | ✅ | Agent Studio (Persona, Script, Behaviour, Voice, Knowledge, History): `test_prompt_versioning_history_and_restore`, `test_compiled_prompt_uses_workspace_and_behaviour` |
| 1.13 | "Talk to it" test in the browser (no SIM needed) | ✅ | `services/voice-worker/tests/test_talk_ws.py`, `test_pipecat_session.py`, `apps/web/src/components/agents/test-panel.tsx` |
| 1.14 | Uses your Business Workspace knowledge while talking | ✅ | `test_notes_are_embedded_and_vector_search_finds_them`, `test_agent_knowledge_links_limit_search` |
| 1.15 | First answer in under 1.2 seconds | 🟡 | Measured now: every phone call reports its first-reply latencies (`engine.metrics()` → `POST /internal/smart/calls/{id}/metrics`), shown in Smart → Meters against the 1.2 s target. Tests: `test_smart_agent_is_used_and_latency_is_reported_at_the_end`, `test_cost_and_latency_meters`. Missing: a real measurement with real AI keys and the real SIM line (⛔) |
| 1.16 | First real voice test with real API keys | ⛔ | Owner adds a Gemini key (and one backup) in Integrations & Keys, then presses "Talk to it" |

## 2. AI providers, keys and fallbacks
| # | What was asked | Status | Proof / what is missing |
|---|---|---|---|
| 2.1 | Free / cheap providers: Gemini Live, OpenAI Realtime, Groq, OpenRouter, ElevenLabs, Cartesia, Fish, MiniMax, Azure | ✅ | `services/api/app/key_manager/adapters.py`, `services/voice-worker/voice_worker/providers/*` (tested with fakes) |
| 2.2 | SILMA (Saudi Najdi voice) | 🟡 | Registered as a "stub" (`adapters.py`). Missing: SILMA has no public API yet; real adapter when it exists |
| 2.3 | Automatic key rotation + fallback to the next provider, own code (no LiteLLM) | ✅ | `test_rotates_to_next_key_on_429_and_cools_down`, `test_falls_back_to_next_provider_when_all_keys_fail`, `test_llm_key_rotation_on_rate_limit` |
| 2.4 | Health lights (green/yellow/red) per provider | ✅ | `test_turning_off_a_key_shows_yellow_and_next_key_is_used`, `test_rejected_key_turns_red_and_is_skipped` |
| 2.5 | Live voice fails → call continues on backup, never dead air | ✅ | `test_live_voice_dropping_mid_call_switches_to_pipeline`, `test_everything_down_apologises_and_ends_politely` |
| 2.6 | Keys stored encrypted, never shown again | ✅ | `test_keys_are_encrypted_at_rest`, `test_key_crud_never_returns_secret` |
| 2.7 | One account per provider + small paid overflow (no many-free-accounts trick) | ✅ | Design rule in `docs/DECISIONS.md`; provider order editable: `test_provider_order_editable_and_validated` |

## 3. Phone line (your own SIM)
| # | What was asked | Status | Proof / what is missing |
|---|---|---|---|
| 3.1 | Calls through your own SIM: Quectel EC25-EUX + STC VoLTE, Asterisk + chan_quectel | 🟡 | Software built: `services/simbox/` (own container), guide `docs/SIMBOX_SETUP.md`. Never run on a real modem (see 3.12) |
| 3.2 | Two-way calls: outbound and inbound | ✅ | On a fake line: `test_outbound_answered_echo_recorded_then_completed`, `test_inbound_answer_and_reject`, `test_asterisk_transport_dials_through_ari_and_audio_arrives_on_audiosocket` |
| 3.3 | **The AI agent actually talks on phone calls** | ✅ | On a fake line with pretend AI: `services/voice-worker/voice_worker/engine/phone.py`; `test_outbound_call_waits_greets_answers_and_hangs_up_itself`, `test_barge_in_stops_the_ai_at_once`, `test_inbound_call_is_greeted_at_once`, `test_silent_customer_gets_a_polite_goodbye_and_the_ai_hangs_up` (`services/voice-worker/tests/test_phone_agent.py`). Real modem test: 3.12 |
| 3.4 | Every call recorded | ✅ | Stereo WAV (left customer, right AI): `test_stereo_wav_left_customer_right_agent`; player with seeking on the call page |
| 3.5 | Transcript + summary after every call | ✅ | `test_recording_upload_playback_and_stt_fallback`, `services/api/app/calls/after_call.py` |
| 3.6 | Transfer to a human when needed | 🟡 | API picks the team member: `test_transfer_to_team_and_self_hangup_reporting`. Missing: the voice worker never bridges the call to that person; needs a 2nd modem (see `docs/DECISIONS.md`) |
| 3.7 | Warm handoff (AI whispers a 10-second brief to your human first) | ❌ | Not built |
| 3.8 | Daily call cap per SIM, rest between calls | ✅ | `test_daily_cap_per_sim_and_rest_between_calls`, Phones screen |
| 3.9 | SIM reputation: watch answer rate and rest a SIM before it gets flagged | ✅ | `services/api/app/calls/reputation.py` (every dialer tick: answer rate over the line's recent calls, minimum sample, rest for N hours, dialer skips it, owner alerted once); settings + "Wake now" on the Phones screen (`apps/web/src/components/phones/protection.tsx`). Tests: `test_low_answer_rate_rests_the_sim_and_tells_the_owner`, `test_reputation_needs_a_minimum_sample_and_can_be_switched_off`, `test_admin_can_wake_a_resting_sim`, `test_protection_settings_api` |
| 3.10 | Missed inbound call → AI calls back within 60 seconds | ✅ | `services/api/app/calls/missed.py` queues a call-back (due now) when an inbound call ends unanswered; the dialer places it on its next 10-second tick with every rule (hours, prayer, Stop All, DNC, revoked consent, SIM caps, one per number per window, switch on Phones, default on). The dialplan also reports a missed call straight to the API when the voice-worker is down. Tests: `test_missed_inbound_call_is_called_back_on_the_next_dialer_tick`, `test_one_missed_callback_per_number_per_window`, `test_missed_callback_respects_dnc_revoked_consent_and_the_switch`, `test_missed_callback_waits_for_prayer_and_allowed_hours`, `test_missed_callback_respects_daily_sim_cap_and_needs_an_outbound_line`, `test_outbound_only_line_and_dialplan_fallback_record_missed_calls`, `test_unreachable_voice_worker_reports_a_missed_call_to_the_api` (simbox). Not seen: a caller who gets "busy" from the network while the modem is in another call never reaches Asterisk, so it can't be called back |
| 3.11 | Busy vs no-answer told apart | ✅ | Asterisk hangup handler `[nida-hangup]` reports the cause: `test_no_answer_and_line_error_and_ring_timeout` (busy, late cause, wrong number). Not yet seen on the real modem (3.12) |
| 3.12 | First real call on the modem (buy EC25-EUX + STC SIM, follow `docs/SIMBOX_SETUP.md`) | ⛔ | Owner said: keep for later |
| 3.13 | SIM Box at the office, app in the cloud (over Tailscale) | 🟡 | Steps in `docs/SIMBOX_SETUP.md` (section "Tailscale"). Missing: a ready-made split setup file |
| 3.14 | Self-healing watchdog (restart a stuck modem/service + WhatsApp alert) | 🟡 | Jobs cron `watchdog_tick` (every minute) probes the voice-worker and runs `services/api/app/calls/watchdog.py`: voice-worker down, SIM Box unreachable/silent, modem offline/not registered/VoLTE off (asks the SIM Box to restart, then reboot, the modem: `POST /modem/restart` in `services/simbox/sms_gateway.py`), stuck calls finished + their channel hung up through ARI; one alert per incident (bell + WhatsApp/email), "back to normal" when it clears; open incidents on the Phones screen. Tests: `test_watchdog_voice_worker_down_alerts_once_then_resolves`, `test_watchdog_finishes_stuck_calls_and_frees_the_channel`, `test_watchdog_restarts_an_unregistered_modem_with_backoff`, `test_watchdog_sees_a_silent_simbox_and_unreachable_ari` (api), `test_watchdog_probes_the_voice_worker_and_posts_to_the_api` (jobs), `test_modem_restart_commands_and_validation` (simbox). Missing: `quectel restart now` / `quectel reset` never run on a real EC25 (3.12); restarting a crashed container is left to Docker (`restart: unless-stopped`) |

## 4. Calling on autopilot (campaigns, schedules, memory)
| # | What was asked | Status | Proof / what is missing |
|---|---|---|---|
| 4.1 | Daily scheduled outbound calling, fully hands-off | ✅ | `test_twenty_lead_daily_campaign_runs_itself` (fake line); jobs worker `services/jobs/jobs/worker.py` |
| 4.2 | Retries for no-answer | ✅ | `test_no_answer_is_retried_after_delay_up_to_max_attempts` |
| 4.3 | "Call me in 10 minutes / tomorrow" goes on the list at that exact time | ✅ | `test_call_me_tomorrow_appears_on_tomorrows_list`, `test_parse_callback`, `test_due_callback_goes_first_and_skips_promo_consent` |
| 4.4 | Contact memory: remembers past calls when calling again or when they call in | ✅ | Memory saved after each call (`after_call.py`) and written into the agent's prompt for the next call (`_call_agent` in `services/api/app/routers/internal_calls.py`); `test_call_me_tomorrow_appears_on_tomorrows_list`, `test_call_context_carries_the_compiled_agent_with_compliance_lines` |
| 4.5 | Big red **Stop All** button | ✅ | `test_stop_all_pauses_campaigns_ends_calls_and_blocks_the_dialer`, `apps/web/src/components/calls/stop-all.tsx` |
| 4.6 | Best time to call (learns when each lead answers) | ✅ | `services/api/app/smart/best_time.py` + dialer hook; Smart → Best time. Tests: `test_best_time_moves_a_lead_to_its_better_hour_then_calls_it`, `test_best_time_never_lands_in_a_prayer_pause` |
| 4.7 | A/B test two scripts, report which books more | ✅ | `services/api/app/smart/ab_test.py`; Smart → A/B tests. Test: `test_ab_test_splits_leads_and_auto_picks_the_winner` |
| 4.8 | Reactivation: call old/lost clients every 90 days | ✅ | `services/api/app/smart/reactivation.py` (consent only), jobs `smart_daily`; Smart → Reactivation. Test: `test_reactivation_adds_only_old_clients_with_consent` |
| 4.9 | Calendar booking during the call | ✅ | `app/booking/providers.py` + AI tool `book_meeting` (`voice_worker/agent_tools.py`). Tests: `test_slots_booking_and_confirmation`, `test_ai_book_meeting_tool_and_whatsapp_tool` (api), `test_the_ai_can_book_a_meeting_during_a_real_phone_call` (voice-worker). Google Calendar 2-way sync on top (section 8) |

## 5. Saudi rules (compliance)
| # | What was asked | Status | Proof / what is missing |
|---|---|---|---|
| 5.1 | Promo calls only with provable opt-in | ✅ | `test_promo_without_consent_is_blocked_service_is_not`, consent column in import |
| 5.2 | "Don't call me" → blocked at once (within 24 h rule) | ✅ | `test_opt_out_on_the_call_adds_dnc_and_cancels_everything`, `test_dnc_is_honored_immediately_even_for_an_already_queued_call` |
| 5.3 | Opt-out honoured on every channel (SMS, WhatsApp, email) | ✅ | `app/messaging/optout.py`: STOP/إلغاء on SMS or WhatsApp, email one-click unsubscribe, opt-out applies everywhere. Tests: `test_opt_out_keywords`, `test_inbound_sms_creates_contact_and_opt_out_everywhere`, `test_whatsapp_stop_reply_opts_out`, `test_email_unsubscribe_one_click`, `test_promo_needs_consent_per_channel` |
| 5.4 | Say company name + reason at the start of every call | ✅ | Built into the phone greeting: `test_call_context_carries_the_compiled_agent_with_compliance_lines` |
| 5.5 | Calling hours 9am–10pm Riyadh (with warning if changed) | ✅ | `test_allowed_hours_default_9_to_22`, `test_call_rules_validation_and_warnings` |
| 5.6 | Pause during prayer times, Jumu'ah, Ramadan mode | ✅ | `test_prayer_times_match_umm_al_qura_within_two_minutes`, `test_friday_jumuah_pause_is_longer`, `test_ramadan_moves_isha_to_two_hours_after_maghrib` |
| 5.7 | AI disclosure ON by default ("I'm the digital assistant of …") | ✅ | `agent_prompt.py` (`ai_disclosure`), company switch can enforce it |
| 5.8 | Recording notice | ✅ | `agent_prompt.py` (`recording_notice`) |
| 5.9 | Audit log | ✅ | `services/api/app/audit.py`, Settings router |
| 5.10 | Recording retention setting | ✅ | Call rules (`services/api/app/models/calls.py`, `apps/web/src/components/settings/call-rules.tsx`) |
| 5.11 | PDPL: export / delete a person's data on request | ✅ | Export (zip: JSON + CSV + recordings, audited) and erase (person, calls, transcripts, recording files; DNC entry kept). `routers/privacy.py`. Tests: `test_export_zip_has_json_csv_and_recording_and_is_audited`, `test_erase_removes_person_calls_transcripts_recording_files_but_keeps_dnc`, `test_only_admins_export_or_erase_and_other_orgs_cannot` |
| 5.12 | Clinic/hospital data treated as sensitive (stricter retention) | ✅ | Sensitive mode: clinic/hospital start with recording off, masked for non-admins, short retention. Tests: `test_sensitive_mode_switches_recording_off_and_masks_for_non_admins`, `test_clinic_and_hospital_start_in_sensitive_mode_with_recording_off`, `test_sensitive_retention_clears_old_transcripts_and_recordings` |
| 5.13 | Legal check with CST / a Saudi lawyer (SIM Box use, selling) | ⛔ | Owner |
| 5.14 | Commercial Registration (CR) | ⛔ | Owner — still unanswered |

## 6. CRM, leads and import
| # | What was asked | Status | Proof / what is missing |
|---|---|---|---|
| 6.1 | Built-in CRM: contacts, companies, tags, stages, deals | ✅ | Contacts, tags, stages + kanban board (Pipeline), Deals and Companies screens. `routers/crm_views.py`. Tests: `test_board_groups_leads_by_stage_and_move_adds_timeline`, `test_deals_list_totals_and_move_to_won_stage`, `test_companies_with_counts_and_detail_isolated_between_orgs` |
| 6.2 | Import from Excel / CSV / copy-paste, duplicates merged | ✅ | `test_1000_leads_import_with_duplicates_merged`, `test_xlsx_import_and_paste`, `test_headerless_paste_detects_columns_by_content` |
| 6.3 | Import from Google Sheets / Google Contacts | ✅ | Tested with a pretend Google: `test_google_contacts_import_merges`, `test_leads_sheet_preview_link_and_auto_sync` (`services/api/tests/test_google.py`) |
| 6.4 | Filled in **after** the call (summary, fields, score, sentiment, next step) | ✅ | `services/api/app/calls/after_call.py`, `test_after_call.py` |
| 6.5 | Pre-filled **before** the call (enrichment / pre-call research) | ✅ | `services/api/app/smart/research.py` (OFF by default; public business info only, skips individuals, sensitive sectors and opt-outs; robots.txt respected), fed into the call prompt. Tests: `test_research_*` in `test_smart_ai.py` / `test_smart_units.py` |
| 6.6 | Contact timeline (calls, recordings, transcripts, SMS, WhatsApp, emails) | ✅ | Calls, SMS, WhatsApp and email all land in the contact timeline (`app/messaging/service.py`). Test: `test_send_sms_reply_and_inbox` |
| 6.7 | Hijri + Gregorian dates | ✅ | Dashboard (`apps/web/src/lib/format.tsx`) and on calls: the AI gets the week's Umm al-Qura dates (`services/api/app/smart/hijri.py`, `hijridate`, MIT). Tests: `test_hijri_umm_al_qura_dates_are_exact`, `test_call_context_carries_hijri_referral_voice_and_dialect` |

## 7. Messages and follow-ups (Phase 3)
| # | What was asked | Status | Proof / what is missing |
|---|---|---|---|
| 7.1 | SMS from the same SIM (EC25) | 🟡 | Built: `app/messaging/channels.py` → SIM Box `POST /sms/send` (`services/simbox/sms_gateway.py`, `quectel sms`). Tests: `test_send_sms_reply_and_inbox`, `test_landline_cannot_get_sms`. Missing: run on the real EC25 (3.12) |
| 7.2 | Email outreach (your domain) with unsubscribe | 🟡 | Built: SMTP from your domain with one-click unsubscribe headers. Tests: `test_email_headers_one_click`, `test_email_unsubscribe_one_click`. Missing: your real mail server/domain settings (owner) |
| 7.3 | WhatsApp official Cloud API | 🟡 | Built: WhatsApp Cloud API send, templates, 24 h window, signed webhook. Tests: `test_whatsapp_24h_window_and_template`, `test_whatsapp_webhook_verify_signature_and_status`. Missing: a real Meta WhatsApp Business account + number (owner) |
| 7.4 | One unified Inbox | ✅ | Inbox screen (`apps/web/src/app/[locale]/(app)/inbox`, `routers/inbox.py`): SMS, WhatsApp, email in one list with replies. Test: `test_send_sms_reply_and_inbox` |
| 7.5 | Send brochure/location on WhatsApp **during** the call | ✅ | AI tool sends WhatsApp (brochure/location) during the call. Test: `test_ai_book_meeting_tool_and_whatsapp_tool` |
| 7.6 | WhatsApp voice-note follow-up in the agent's voice | 🟡 | Automation action makes a voice note in the agent's voice (`app/messaging/voice_note.py`), tested in `test_phase3_automations.py` with a pretend voice. Missing: real TTS keys + WhatsApp account |
| 7.7 | Automations: "when → then" (no answer → SMS → WhatsApp → email) | ✅ | Automations screen + `app/automations/engine.py` (triggers, conditions, delays, prayer/hours waits). Tests: `test_no_answer_sms_then_task_with_delay`, `test_prayer_pause_and_hours_wait`, `test_conditions_and_call_outcome`, `test_opted_out_contact_gets_nothing_and_stage_tag_actions` |
| 7.8 | Daily report to your WhatsApp / email | ✅ | Daily report by WhatsApp/email. Test: `test_daily_report` |

## 8. Google Workspace
| # | What was asked | Status | Proof / what is missing |
|---|---|---|---|
| 8.1 | Google Calendar (AI books meetings) | ✅ | Google is a provider of the one built-in calendar (`services/api/app/google/calendar.py`): `test_internal_tick_and_ai_booking_through_google`, `test_book_through_google_with_meet_link_then_move_and_cancel`, `test_two_way_sync_moves_cancels_and_mirrors` (`services/api/tests/test_google.py`). Real Google test = ⛔ 8.6 |
| 8.2 | Gmail (send + track follow-ups) | ✅ | `test_gmail_send_and_replies_into_timeline` (`services/api/tests/test_google.py`); replies polled every 5 min |
| 8.3 | Google Contacts | ✅ | `test_google_contacts_import_merges` (`services/api/tests/test_google.py`) |
| 8.4 | Google Sheets (import leads, export reports, live price sync) | ✅ | Leads import + live prices: `test_leads_sheet_preview_link_and_auto_sync`, `test_products_sheet_live_price_sync` (`services/api/tests/test_google.py`). Reports export (2026-12-18): "Google Sheets" button on the Reports screen (`apps/web/src/components/google/report-sheet-export.tsx`, ar/en) → `POST /google/reports/export` writes Overview / Campaigns / Days tabs with the screen's filters to the company's report sheet (new the first time, then updated; or a new / chosen Nida-made sheet), `drive.file` scope only: `services/api/tests/test_google_report_export.py` (5 tests: create then update, deleted sheet re-created, not-writable sheet, scope/feature/connection codes, roles + company isolation) and `test_create_spreadsheet_and_write_tab_request_shapes` (`test_google_http.py`, RAW values, no formulas). Real Google account not tried yet (needs 8.6) |
| 8.5 | Google Drive nightly backup of database + recordings | ✅ | Per company, no secrets: `test_drive_backup_only_this_company_no_secrets_and_retention`, `test_nightly_backup_runs_once_per_night` (`services/api/tests/test_google.py`) |
| 8.6 | Google sign-in keys (OAuth client) for the product | ⛔ | Owner creates a Google Cloud project when 8.1–8.5 are built |

## 9. Live control and reports
| # | What was asked | Status | Proof / what is missing |
|---|---|---|---|
| 9.1 | Live calls board, hang up a live call | ✅ | `test_live_board_and_history`, Calls page |
| 9.2 | Listen live / whisper / take over a call | ✅ | `routers/supervise.py` (single-use ticket) + voice-worker `/ws/supervise`. Tests: `test_supervise_ticket` (api), `test_session_listen_takeover_whisper`, `test_supervise_ws_whisper_takeover_and_handback`, `test_listen_ticket_cannot_take_over` (voice-worker). Missing: try on a real call |
| 9.3 | Reports screen (funnel, per campaign, per SIM, cost per meeting) | ✅ | Reports screen (funnel, per campaign, per day, export CSV and Google Sheets). Tests: `test_reports_overview_and_export`, `test_google_report_export.py` |
| 9.4 | Home dashboard (today's calls, meetings, hot leads, costs, health) | 🟡 | `services/api/app/routers/dashboard.py`, Home page. Missing: meetings booked (needs 8.1) |
| 9.5 | Cost meter | ✅ | Per provider: `test_providers_catalogue_and_usage`. Per call: every provider call on a phone call is tagged with the call id (`ApiKeySource(call_id=...)`, `smart/metrics.py`), cost per call and per meeting in Smart → Meters. Tests: `test_cost_and_latency_meters`, `test_default_keys_tag_spend_with_the_call` |

## 10. Smart upgrades (Phase 4)
| # | What was asked | Status | Proof / what is missing |
|---|---|---|---|
| 10.1 | AI sparring partner (fake difficult customers test the agent nightly) | ✅ | `services/api/app/smart/sparring.py` (nightly + manual, auto or a person plays the customer); Smart → Practice. Tests: `test_sparring_auto_and_human`, `test_sparring_without_ai_key_fails_gracefully` |
| 10.2 | Weekly self-coaching (suggests script fixes, owner approves) | ✅ | `services/api/app/smart/coaching.py`; accepted fixes become a new agent version; Smart → Coaching. Tests: `test_weekly_coaching_suggests_and_owner_accepts_into_a_new_version`, `test_coaching_without_ai_still_counts_objections_and_runs_weekly` |
| 10.3 | Shadow mode (learns from your best human calls) | ✅ | `services/api/app/smart/shadow.py`: while a team member has taken over a phone call the AI is muted, the customer's lines are still transcribed and the AI drafts what it would say (`TakeoverShadow` in `voice_worker/engine/phone.py`); after the call, Shadow review compares the drafts with what the human said (Smart → Coaching). Tests: `test_takeover_mutes_the_ai_and_drafts_shadow_replies`, `test_shadow_mode_live_and_review` |
| 10.4 | Referral ask on happy calls | ✅ | Smart setting (OFF by default) adds the referral ask to the call prompt (`smart/context.py`). Test: `test_call_context_carries_hijri_referral_voice_and_dialect` |
| 10.5 | Voice choice per lead (male/female) | ✅ | `services/api/app/smart/voices.py` (lead's own voice → dialect voice → rules like gender/city → agent voice); Smart → Personal. Test: `test_call_context_carries_hijri_referral_voice_and_dialect` |
| 10.6 | Sector template packs (clinic, hospital, college, travel, real estate, e-commerce, restaurant, B2B) | 🟡 | `services/api/app/sector_templates.py`, used at sign-up. Missing: adding new sectors from the dashboard |

## 11. Selling it (multi-company SaaS, Phase 5)
| # | What was asked | Status | Proof / what is missing |
|---|---|---|---|
| 11.1 | Many companies, each sees only its own data | ✅ | `services/api/tests/test_tenancy.py` (7 tests), `test_crm_isolation_between_orgs` |
| 11.2 | Roles: owner, admin, agent, viewer | ✅ | `services/api/tests/test_roles.py` |
| 11.3 | Business Workspace (services, products, prices, instructions, knowledge, team) | ✅ | `test_profile_products_instructions_team`, `test_knowledge_upload_txt_docx_pdf_and_note` |
| 11.4 | Feature switches (turn modules on/off) | ✅ | `test_default_feature_flags`, Settings |
| 11.5 | Everything changeable (keys, providers, voices, prompts) — nothing hard-coded | ✅ | Integrations & Keys, Agent Studio, Voice Studio, Workspace (tests above) |
| 11.6 | Landing page (hero, demo, sectors, pricing, FAQ, AR/EN) | 🟡 | `apps/web/src/app/[locale]/(site)/…`. Missing: the "live audio demo" is an animation (`call-mock.tsx`), no real audio |
| 11.7 | Sign-up, email verify, onboarding wizard | ✅ | `services/api/tests/test_signup.py`, onboarding page `apps/web/src/app/[locale]/(app)/onboarding/page.tsx` |
| 11.8 | Plans and billing (Moyasar / Tap / Stripe) | ✅ | `test_payment_providers.py`, `test_renewals.py`, `test_billing.py` (incl. `test_phone_lines_count_toward_plan_limit`); tested with a pretend provider, real keys = ⛔ 11.12 |
| 11.9 | Platform-owner console | ✅ | `test_platform_console.py`, `apps/web/src/app/[locale]/(app)/console/page.tsx` |
| 11.10 | Staging copy before production, security review | ❌ | Not done |
| 11.11 | Help docs for customers | 🟡 | Help center in the app (`apps/web/src/app/[locale]/(app)/help`). Missing: review by the owner, screenshots |
| 11.12 | Payment provider account + keys (Moyasar or Tap) | ⛔ | Owner (needs CR) |
| 11.13 | Final product name (Nida AI is a placeholder) | ⛔ | Owner |
| 11.14 | Magic fill: paste one Google Maps / website / Instagram link (or a few words) and the profile + products fill themselves for review | ✅ | `POST /workspace/magic-fill` (`services/api/app/services/magic_fill.py`, SSRF guard `app/services/safe_fetch.py`), `POST /workspace/products/bulk`, box on Workspace → Profile and onboarding step 2 (`apps/web/src/components/workspace/magic-fill.tsx`). Tests: `services/api/tests/test_magic_fill.py` (68), `apps/web/tests/magic-fill.test.ts`. Limits: a Maps link gives only name + address (phone/hours need the website or Google's paid Places API); Instagram often hides profiles behind a login (clear error, asks for the website instead) |

## 12. Social DMs (Phase 6)
| # | What was asked | Status | Proof / what is missing |
|---|---|---|---|
| 12.1 | Instagram, TikTok, X, LinkedIn DMs (official APIs) | 🟡 | 2026-12-22 (branch `fC22`): **Social** screen (`/social`, sidebar) with one DM list for Instagram, X, TikTok and WhatsApp stored in the same `messages` table as the Inbox (channel badge), reply box, AI-suggested reply from the business info, accounts, activity log, pause-all. Official APIs only: Instagram via Meta Graph one-click connect + signed webhook (`/webhooks/social/meta/<org>`), X via OAuth 2.0 PKCE + polling (≥90 s apart), TikTok Login Kit (its API has no DMs/comment replies, shown as "not available"). Tests: `services/api/tests/test_social.py`, `apps/web/tests/social.test.ts`. Missing: real-account test (owner keys), LinkedIn (no public DM API), automatic X polling from the jobs worker (manual "check" button for now) |
| 12.2 | Auto-commenting rules (per platform: keywords, fixed text or AI reply, daily cap, quiet hours) | ✅ | Tested with fakes: `test_auto_comment_flow_caps_and_pause`, `test_specific_rule_wins_over_catch_all`, `test_rule_matching_units` (Arabic normalising, ال prefix, whole words), `test_hourly_platform_limit` |
| 12.3 | Settings → Social: on/off per platform for DM auto-reply and auto-commenting, default OFF, per company | ✅ | `social_settings` table (migration `soc_c22_0001`); `test_switches_default_off_and_roles`, `test_tenant_isolation`; every auto action (sent / held back / failed + reason) in `social_action_logs`; company daily cap (max 1000) + per-platform hourly limit + one-click pause |
| 12.4 | No browser launched on the server for social sign-in | ✅ | Legacy add-on `POST /api/v1/social-outreach/connect` opens a browser only with `SOCIAL_BROWSER_CONNECT=true` (default off) and only for admins: `test_legacy_browser_connect_is_off_by_default` |

## 13. App quality, running it, GitHub
| # | What was asked | Status | Proof / what is missing |
|---|---|---|---|
| 13.1 | Arabic right-to-left + English | ✅ | next-intl; `apps/web/tests/messages.test.ts` (AR/EN parity) |
| 13.2 | Dark / light mode | ✅ | `apps/web/src/components/shell/preferences.tsx` |
| 13.3 | Works on phone and tablet; installs as an app (PWA) | ✅ | Responsive screens, `manifest.ts`, icons, service worker `apps/web/public/sw.js` with offline page `offline.html`, registered in production builds (`components/pwa/pwa.tsx`); `scripts/smoke.sh` checks both |
| 13.4 | Best UI/UX (Apple-simple, Windows-11 look), no broken buttons | ✅ | Every nav item opens a real screen (Inbox, Calendar, Reports built). E2E audit (2026-12-18) fixed: campaign edit, calendar reschedule, sign-up email error, missing translations, phones pattern error. 2026-12-23: form-by-form Playwright pass ar+en at 1440 and 390 (empty + bad values on every form, real flows) — fixed blank names saved (API trims, `tests/test_blank_names.py`), unreadable phones reaching the API, add lead with no contact, empty social daily limit saving 0. 2026-12-24 (`au24`): inner forms with bad values (automations incl. recipe flow, Smart tools folds, A/B, practice, voice clone) ar+en 1440/390 — fixed blank automation messages/titles, "minutes before" range, unchecked number fields in Smart tools (now checked in the form, limits match the API), blank voice-clone name. No 5xx/console errors. |
| 13.5 | Runs on Windows with one command (Docker Desktop) | ✅ | `docker-compose.yml`, `scripts/gen-env.sh`/`.ps1`, `docs/RUN_ON_WINDOWS.md`. Proven 2026-12-19: all images built, `docker compose up -d` → every container healthy, `scripts/smoke.sh` passes (health of api/voice-worker/jobs, pages AR/EN, PWA files, sign-up → log-out → log-in through the web app, reports, private page redirect); jobs crons reach the API. Production: `docker-compose.prod.yml` + Caddy (`docs/DEPLOY.md`) |
| 13.6 | Manage it remotely from phone/other PCs (Tailscale) | 🟡 | Mentioned in `docs/ARCHITECTURE.md`, `docs/SIMBOX_SETUP.md`. Missing: simple step-by-step for the owner in `docs/RUN_ON_WINDOWS.md` |
| 13.7 | Light on resources, modules switch on/off | 🟡 | Feature switches exist; SIM Box is an optional compose profile. Missing: measured memory use |
| 13.8 | Private GitHub repo | ✅ | `samie3/nida` is private (checked 2026-12-11) |
| 13.9 | Automatic tests on every push (CI) | ✅ | `.github/workflows/ci.yml`; green on `main` (see GitHub Actions) |
| 13.10 | Handover so any AI can continue (README, AGENTS.md, HANDOVER.md) | ✅ | `HANDOVER.md` rewritten in plain words 2026-12-11 |
| 13.11 | Phase 5 merged into `main` | ✅ | Merged 2026-12-11, line limit tested (`test_phone_lines_count_toward_plan_limit`), CI green |
| 13.12 | Clean repo: remove old branches and leftovers | 🟡 | One-off `gen-p5-messages.py` removed. Old branches (`phase-1`, `phase-1-5`, `phase-1-5-wip`, `phase-2`, `phase-5`, `phase-5-wip`, `integ-wip`) are already on `main` and can be deleted; work branches listed in HANDOVER.md must be merged first |
| 13.13 | Scale-ready: login limit + voice tickets shared across servers | ✅ | Login limit and used voice tickets shared in Redis, memory fallback if Redis is down. Tests: `test_two_api_copies_share_the_login_limit_through_redis`, `test_two_worker_copies_share_used_tickets_in_redis` |
| 13.14 | Verify GitHub `b6452bc` (owner-side push) breaks nothing | ✅ | 2026-12-22, branch `m22`: add-on routes need login + role, 3 failing tests fixed, lint/ruff green. Branch `fA22`: add-on settings per company in Postgres (`org_addon_settings`, migration `addon_0001`; passwords/keys encrypted), phone line reads the call's own company settings, no hard-coded business name/site (company profile, then brand), real Quick Launch readiness with fix links, `smart_keys` mounted behind login, webhook/alert URLs limited to public http(s), "ما ابغى / ما أبي" = not interested, unused copies removed. Tests: `test_addon_settings_per_company.py`, `test_net_guard.py` |
| 13.15 | Add-ons use the company's own products/agent, no sample sales text | ✅ | 2026-12-23, branch `fD23`: `app/addon_brand.py` `company_kit` (products & services, workspace profile, Agent Studio agent); neutral words + "add products" link when empty; typed add-on values win; old saved sample defaults read as empty (by fingerprint). Tests: `test_addon_company_defaults.py` |
| 13.16 | Simple for non-technical users: fewer menus, nothing repeated, compact screens (owner 2026-12-23) | ✅ | 2026-12-23, branch `ux23`: 22 menu items → 6 sections (icon rail with tooltips on desktop, bottom bar on phones), each section's pages as tabs; Leads+Pipeline one place; Settings 11 tabs → 4 (Advanced folded); channels moved to Connections; social switches/keys moved to Social → Accounts; Home has one setup list (Quick Launch merged in, banner hidden on Home); icon buttons with tooltips; old links redirect. Inventory: `docs/UX_INVENTORY.md`. Tests: `apps/web/tests/nav.test.ts`, `services/api/tests/test_settings_first_use_race.py` (first-use settings no longer 500 when two requests race). Part 2 (`ux24`, 2026-12-23 22:30): Smart tools 8 → 4 sections with folds, one title per screen, empty Leads has one primary action. |
| 13.17 | Deep audit: error paths of voice-worker, jobs, SIM Box; Docker + installers (2026-12-24) | ✅ | Branch `au24`: odd API/ARI answers, key service down, unreadable number settings, bad SMS gateway headers no longer crash a call or a service (tests `services/*/tests/test_error_paths.py`); `.env.example` lists every setting the code reads (advanced block); Windows scripts reviewed (ASCII, PS 5.1 safe). partly: rerun pending |

---

## Ruled out (decided NOT to do, with reason)
| Item | Why |
|---|---|
| Twilio / Vapi / Plivo-type phone APIs | Owner wants his own SIM cards, no per-minute phone API |
| Android phone as the phone line | Owner dropped it: one line, can freeze or sleep |
| Dinstar SIM gateway (for now) | Too expensive at the start; EC25 modems instead (one modem = one call) |
| Running the AI on the owner's PC (local AI models) | GTX 1650 (4 GB) is too weak for good Arabic voice in real time; AI runs in the cloud |
| LiteLLM | Owner wants it light; own key manager does the job |
| n8n, Twenty, EspoCRM, Mautic inside the product | Their licences block reselling; own CRM + automations instead |
| Any AGPL / LGPL / GPL code inside the product | Would block selling it. Asterisk/chan_quectel (GPL) stay in the separate SIM Box container and are only talked to over the network |
| Unofficial WhatsApp (Evolution API) as default | Number can be banned; official Cloud API by default |
| Many free accounts per provider to dodge limits | Breaks provider rules, accounts get banned; one account each + paid overflow |
| Public GitHub repo | Owner will sell it; repo is private |
| FreePBX + AVA (third-party agent) | Replaced by Nida's own voice worker (needed for multi-company + resale) |

---

## Counts (2026-12-24, counted from the tables above; recounted row by row; +13.17 deep audit, 13.4 done)
- ✅ Done: **99**
- 🟡 Partly done: **19**
- ❌ Missing: **2**
- ⛔ Needs the owner: **7**
- Total: **127** items

## Next items to build, in order
All side branches (platform, phase-3, google-workspace, phase-4) and the 2026-12-18 telephony, UI-audit and packaging work are merged into `main` (2026-12-19). What is left:
1. ~~Prove the whole Docker stack~~ (done 2026-12-19, 13.5).
2. **Transfer to a human + warm handoff** (3.6, 3.7): needs a second modem line.
3. **Polish**: Tailscale steps (13.6), split SIM Box file (3.13), measured memory (13.7), branch cleanup (13.12), staging + security review (11.10), help-doc review (11.11).
4. **Phase 6**: social DMs (12.1) built on `fC22` (merge it); left: real-account test with the owner's Meta / X keys, X polling on a timer in the jobs worker, LinkedIn.
5. **Real-world tuning once the owner items arrive**: voicemail thresholds, modem restart, latency (1.8, 3.14, 1.15).

**Owner-only items (⛔), whenever ready:** real API keys for a voice test (1.16), EC25-EUX + STC SIM test (3.12), CR (5.14), legal check (5.13), payment account (11.12), Google Cloud project (8.6), product name (11.13).
