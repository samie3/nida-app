export type VoiceConfig = {
  mode: "auto" | "realtime" | "pipeline";
  realtime_provider: string;
  realtime_voice: string;
  llm_provider: string;
  llm_model: string;
  stt_provider: string;
  tts_provider: string;
  tts_voice: string;
  tts_voice_name: string;
  fallback_voices: Record<string, string>;
  speed: number;
};

export type Objection = { objection: string; answer: string };

export type Agent = {
  id: string;
  name: string;
  role: string;
  persona: string;
  greeting: string;
  goals: string;
  instructions: string;
  languages: string[];
  objections: Objection[];
  polite_close: string;
  disclosure_line: string;
  recording_line: string;
  knowledge_doc_ids: string[];
  ai_disclosure: boolean;
  recording_notice: boolean;
  dialect_mirror: boolean;
  wait_for_callee: boolean;
  barge_in: boolean;
  fillers: boolean;
  filler_phrases: string[];
  silence_timeout_s: number;
  max_silence_prompts: number;
  voice: Partial<VoiceConfig>;
  sounds: Record<string, string | number>;
  is_active: boolean;
  version: number;
  created_at: string;
  updated_at: string;
};

export type AgentVersion = {
  version: number;
  note: string;
  created_at: string;
  created_by: string | null;
  changes: string[];
  current: boolean;
};

export type CatalogProvider = {
  provider: string;
  name: string;
  capabilities: string[];
  keys: number;
  health: "green" | "yellow" | "red" | "unknown";
  stock_voices: ProviderVoice[];
  can_list: boolean;
  can_clone: boolean;
  can_preview: boolean;
  preview: boolean;
  /** VOICE_PROVIDERS=local: previews play an offline stand-in voice, no key needed. */
  offline_preview?: boolean;
};

export type ProviderVoice = { id: string; name: string; language?: string; gender?: string };

export type SavedVoice = {
  id: string;
  name: string;
  provider: string;
  provider_voice_id: string;
  kind: string;
  language: string;
  status: string;
  meta: Record<string, unknown>;
  created_at: string;
  has_sample: boolean;
};

export type Sound = {
  id: string;
  name: string;
  kind: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  created_at: string;
};

export const ROLES = ["sdr", "bdr", "am", "receptionist", "support", "custom"] as const;
export const SOUND_SLOTS = ["greeting", "thinking", "hold", "ambience", "closing"] as const;
export const LLM_PROVIDERS = ["gemini", "openai", "groq", "openrouter"] as const;
export const REALTIME_PROVIDERS = ["gemini", "openai"] as const;
