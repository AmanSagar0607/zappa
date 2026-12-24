const DEFAULT_ENDPOINT = 'https://www.zappa.in/api/ai-crawlers';
const DEFAULT_TIMEOUT_MS = 90_000;
const MAX_TIMEOUT_MS = 120_000;
const REGISTRY = [
  [/\bOAI-SearchBot\b/i, 'OAI-SearchBot', 'OpenAI', 'ai_search_crawler'],
  [/\bChatGPT-User\b/i, 'ChatGPT-User', 'OpenAI', 'ai_assistant_fetcher'],
  [/\bGPTBot\b/i, 'GPTBot', 'OpenAI', 'ai_training_crawler'],
  [/\bClaude-SearchBot\b/i, 'Claude-SearchBot', 'Anthropic', 'ai_search_crawler'],
  [/\bClaude-User\b/i, 'Claude-User', 'Anthropic', 'ai_assistant_fetcher'],
  [/\bClaude-Agent\b/i, 'Claude-Agent', 'Anthropic', 'ai_assistant_fetcher'],
  [/\bClaudeBot\b/i, 'ClaudeBot', 'Anthropic', 'ai_training_crawler'],
  [/\bPerplexity-User\b/i, 'Perplexity-User', 'Perplexity', 'ai_assistant_fetcher'],
  [/\bPerplexityBot\b/i, 'PerplexityBot', 'Perplexity', 'ai_search_crawler'],
  [/\bDuckAssistBot\b/i, 'DuckAssistBot', 'DuckDuckGo', 'ai_search_crawler'],
  [/\bGoogle-Extended\b/i, 'Google-Extended', 'Google', 'ai_training_crawler'],
  [/\bGoogleOther\b/i, 'GoogleOther', 'Google', 'unknown_bot'],
  [/\bGooglebot\b/i, 'Googlebot', 'Google', 'general_search_crawler'],
  [/\bBingbot\b/i, 'Bingbot', 'Microsoft', 'general_search_crawler'],
  [/\bApplebot\b/i, 'Applebot', 'Apple', 'general_search_crawler'],
  [/\bAmazonbot\b/i, 'Amazonbot', 'Amazon', 'unknown_bot'],
  [/\bMeta-ExternalAgent\b/i, 'Meta-ExternalAgent', 'Meta', 'unknown_bot'],
  [/\bBytespider\b/i, 'Bytespider', 'ByteDance', 'ai_training_crawler'],
  [/\bCCBot\b/i, 'CCBot', 'Common Crawl', 'unknown_bot'],
];
const GENERIC_BOT = /(?:\bbot\b|crawler|spider|crawl|slurp|scrapy|archiver|headlesschrome|phantomjs|puppeteer|playwright|selenium|lighthouse|pagespeed|pingdom|uptime|statuscake|gtmetrix|facebookexternalhit|slackbot|discordbot)/i;
const GENERIC_AI_AGENT = /\b(?!user-agent\b)[a-z][a-z0-9._-]*(?:agent|assistant|fetcher)\b/i;
const HOST_LABELS = /^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i;

/** Return a known UA match, explicitly unverified, or null for an ordinary UA. */
export function classifyCrawler(userAgent) {
  if (typeof userAgent !== 'string' || !userAgent.trim()) return null;
  const value = userAgent.slice(0, 1024);
  for (const [pattern, crawler, organization, category] of REGISTRY) {
    if (pattern.test(value)) {
      return { crawler, organization, category, detectionMethod: 'known_user_agent_match', verificationStatus: 'unverified' };
    }
  }
  if (GENERIC_AI_AGENT.test(value)) {
    return { crawler: 'Unknown AI agent', organization: 'Unknown', category: 'ai_assistant_fetcher', detectionMethod: 'generic_ai_agent_match', verificationStatus: 'unverified' };
  }
  if (GENERIC_BOT.test(value)) {
    return { crawler: 'Unknown bot', organization: 'Unknown', category: 'unknown_bot', detectionMethod: 'generic_user_agent_match', verificationStatus: 'unverified' };
  }
  return null;
}

