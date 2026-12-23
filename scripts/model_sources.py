"""Source catalogue for the daily model watch.

Layers follow the brief's rules:
  official  - lab announcements and blogs (can create a model entry)
  hf        - Hugging Face model cards by creation date (can create an entry)
  github    - GitHub releases of official organisations (can create an entry)
  api       - API catalogs and official changelogs (can create an entry)
  papers    - arXiv and Hugging Face daily papers (enrichment only)
  bench     - independent benchmarks (verification only)
  local     - local-run engines and GGUF/MLX uploads (enrichment only)
  news      - news sites (cross-check only, never create an entry)

A source that cannot be reached, needs a key, or shows no dates is reported as
unavailable and the rest of the scan continues.
"""

# Official announcement pages. kind: feed (RSS/Atom), sitemap (urlset with
# lastmod, article dates read from the page), page (listing page; dates read
# from the listing or the newest articles). "path" limits which links count.
OFFICIAL = (
    # Major labs
    ("OpenAI", "feed", "https://openai.com/news/rss.xml", "openai.com", None),
    ("Anthropic", "sitemap", "https://www.anthropic.com/sitemap.xml", "anthropic.com", r"^/news/[^/]+$"),
    ("Google DeepMind", "feed", ("https://deepmind.google/blog/rss.xml", "https://deepmind.google/discover/blog/rss.xml"), "deepmind.google", None),
    ("Google Blog", "feed", "https://blog.google/technology/ai/rss/", "blog.google", None),
    ("Meta AI", "page", "https://ai.meta.com/blog/", "ai.meta.com", r"^/blog/[a-z0-9-]+/?$"),
    ("Meta Newsroom", "feed", "https://about.fb.com/feed/", "about.fb.com", None),
    ("xAI", "page", "https://x.ai/news", "x.ai", r"^/news/[a-z0-9-]+/?$"),
    ("Microsoft Research", "feed", "https://www.microsoft.com/en-us/research/feed/", "microsoft.com", None),
    ("Apple Machine Learning", "feed", "https://machinelearning.apple.com/rss.xml", "machinelearning.apple.com", None),
    ("Amazon Science", "feed", "https://www.amazon.science/index.rss", "amazon.science", None),
    # Open models and infrastructure
    ("Mistral AI", "page", "https://mistral.ai/news", "mistral.ai", r"^/news/[a-z0-9-]+/?$"),
    ("Cohere", "page", "https://cohere.com/blog", "cohere.com", r"^/blog/[a-z0-9-]+/?$"),
    ("NVIDIA Developer", "feed", "https://developer.nvidia.com/blog/feed/", "developer.nvidia.com", None),
    ("NVIDIA Blog", "feed", "https://blogs.nvidia.com/feed/", "blogs.nvidia.com", None),
    ("NVIDIA Research", "page", "https://research.nvidia.com/publications", "research.nvidia.com", r"^/(?:publication|labs)/[^?#]+$"),
    ("AI21", "page", "https://www.ai21.com/blog/", "ai21.com", r"^/blog/[a-z0-9-]+/?$"),
    ("Allen Institute for AI", "page", "https://allenai.org/blog", "allenai.org", r"^/blog/[a-z0-9-]+/?$"),
    ("Hugging Face Blog", "feed", "https://huggingface.co/blog/feed.xml", "huggingface.co", None),
    # New labs and agents
    ("Perplexity", "page", "https://www.perplexity.ai/hub", "perplexity.ai", r"^/hub/blog/[a-z0-9-]+/?$"),
    ("Thinking Machines Lab", "page", "https://thinkingmachines.ai/blog/", "thinkingmachines.ai", r"^/blog/[a-z0-9-]+/?$"),
    ("Sakana AI", "page", "https://sakana.ai/blog/", "sakana.ai", r"^/[a-z0-9-]+/?$"),
    ("Prime Intellect", "page", "https://www.primeintellect.ai/blog", "primeintellect.ai", r"^/blog/[a-z0-9-]+/?$"),
    ("Nous Research", "page", "https://nousresearch.com/blog/", "nousresearch.com", r"^/[a-z0-9-]+/?$"),
    # China
    ("Qwen", "page", "https://qwen.ai/research", "qwen.ai", r"^/blog[^#]*$"),
    ("Qwen (GitHub blog)", "feed", "https://qwenlm.github.io/blog/index.xml", "qwenlm.github.io", None),
    ("DeepSeek", "page", "https://api-docs.deepseek.com/updates", "api-docs.deepseek.com", r"^/news/[a-z0-9-]+/?$"),
    ("ByteDance Seed", "page", "https://seed.bytedance.com/en/blog", "seed.bytedance.com", r"^/en/blog/[^?#]+$"),
    ("Tencent Hunyuan", "page", "https://hunyuan.tencent.com/", "hunyuan.tencent.com", r"^/[^?#]+$"),
    ("Moonshot AI", "page", "https://www.moonshot.ai/", "moonshot.ai", r"^/[^?#]+$"),
    ("MiniMax", "page", "https://www.minimax.io/news", "minimax.io", r"^/news/[a-z0-9-]+/?$"),
    ("Baidu ERNIE", "page", "https://yiyan.baidu.com/blog/", "baidu.com", r"^/blog/[^?#]+$"),
    ("StepFun", "page", "https://www.stepfun.com/", "stepfun.com", r"^/[^?#]+$"),
    ("InternLM", "page", "https://internlm.intern-ai.org.cn/", "intern-ai.org.cn", r"^/[^?#]+$"),
    ("Shanghai AI Laboratory", "page", ("https://www.shlab.org.cn/", "https://www.shlab.org.cn/news/5443279"), "shlab.org.cn", r"^/news/[^?#]+$"),
    # Image, video and music
    ("Runway", "page", "https://runwayml.com/news", "runwayml.com", r"^/(?:news|research)/[a-z0-9-]+/?$"),
    ("Midjourney", "feed", "https://updates.midjourney.com/rss/", "midjourney.com", None),
    ("Black Forest Labs", "page", "https://bfl.ai/blog", "bfl.ai", r"^/blog/[a-z0-9-]+/?$"),
    ("Stability AI", "feed", ("https://stability.ai/news?format=rss", "https://stability.ai/news-updates?format=rss"), "stability.ai", None),
    ("Ideogram", "page", "https://ideogram.ai/features", "ideogram.ai", r"^/(?:features|models)/[a-z0-9.-]+/?$"),
    ("Luma AI", "page", "https://lumalabs.ai/news", "lumalabs.ai", r"^/news/[a-z0-9-]+/?$"),
    ("Suno", "page", "https://suno.com/blog", "suno.com", r"^/blog/[a-z0-9-]+/?$"),
    ("Kling AI", "page", "https://app.klingai.com/global/release-notes", "klingai.com", r"^/global/release-notes/[^?#]+$"),
    # Voice and speech
    ("ElevenLabs", "page", "https://elevenlabs.io/blog", "elevenlabs.io", r"^/blog/[a-z0-9-]+/?$"),
    ("Cartesia", "page", "https://cartesia.ai/blog", "cartesia.ai", r"^/blog/[a-z0-9-]+/?$"),
    ("Sesame", "page", "https://www.sesame.com/research", "sesame.com", r"^/research/[a-z0-9-]+/?$"),
    ("Fish Audio", "page", "https://fish.audio/blog/", "fish.audio", r"^/blog/[a-z0-9-]+/?$"),
    ("Gradium", "page", "https://gradium.ai/blog", "gradium.ai", r"^/blog/[a-z0-9-]+/?$"),
    ("Zyphra", "sitemap", "https://www.zyphra.com/sitemap.xml", "zyphra.com", r"^/our-work/[a-z0-9-]+/?$"),
    # Robotics and science
    ("Physical Intelligence", "page", "https://www.physicalintelligence.company/blog", "physicalintelligence.company", r"^/blog/[a-z0-9-]+/?$"),
    ("Isomorphic Labs", "page", ("https://www.isomorphiclabs.com/blog", "https://www.isomorphiclabs.com/news", "https://www.isomorphiclabs.com/"), "isomorphiclabs.com", r"^/(?:articles|blog|news)/[a-z0-9-]+/?$"),
)

# Hugging Face organisations checked by creation date (new model cards).
HF_ORGS = (
    "meta-llama", "facebook", "google", "mistralai", "Qwen", "deepseek-ai", "microsoft", "nvidia",
    "allenai", "internlm", "ByteDance", "ByteDance-Seed", "tencent", "moonshotai", "zai-org",
    "MiniMaxAI", "openai", "CohereLabs", "ai21labs", "xai-org", "apple", "amazon", "ibm-granite",
    "stepfun-ai", "baidu", "black-forest-labs", "stabilityai", "ideogram-ai", "Lightricks", "Wan-AI",
    "HuggingFaceTB", "NousResearch", "PrimeIntellect", "SakanaAI", "perplexity-ai", "sesame",
    "fishaudio", "Zyphra", "kyutai", "physical-intelligence", "OpenGVLab", "XiaomiMiMo",
    "inclusionAI", "LiquidAI", "AmphionLive",
)
# Organisations also checked for weights newly added to an existing repository.
HF_WEIGHT_ORGS = (
    "meta-llama", "google", "mistralai", "Qwen", "deepseek-ai", "microsoft", "nvidia", "openai",
    "black-forest-labs", "ideogram-ai", "MiniMaxAI", "moonshotai", "zai-org", "tencent", "xai-org",
)

# Official GitHub organisations: releases published in the window.
GITHUB_ORGS = (
    "deepseek-ai", "QwenLM", "InternLM", "mistralai", "meta-llama", "google-deepmind", "openai",
    "anthropics", "MoonshotAI", "zai-org", "MiniMax-AI", "Tencent-Hunyuan", "ByteDance-Seed",
    "stepfun-ai", "black-forest-labs", "Stability-AI", "allenai", "xai-org", "PaddlePaddle",
    "Wan-Video", "FunAudioLLM",
)

# API catalogs. kind: openrouter (public JSON), json (public JSON list with a
# creation time), keyed (needs an API key; reported, not scanned).
API_CATALOGS = (
    ("OpenRouter Models", "openrouter", "https://openrouter.ai/api/v1/models", "openrouter.ai"),
    ("Together AI Models", "keyed", "https://api.together.xyz/v1/models", "together.ai"),
    ("Fireworks AI Models", "keyed", "https://api.fireworks.ai/inference/v1/models", "fireworks.ai"),
    ("Groq Models", "keyed", "https://api.groq.com/openai/v1/models", "groq.com"),
    ("Replicate Explore", "keyed", "https://api.replicate.com/v1/models", "replicate.com"),
    ("fal.ai Models", "fal", "https://api.fal.ai/v1/models?limit=100", "fal.ai"),
)

# Official changelogs and regional provider release notes (dated entries).
CHANGELOGS = (
    ("Gemini API Changelog", ("https://ai.google.dev/gemini-api/docs/changelog.md.txt", "https://ai.google.dev/gemini-api/docs/changelog"), "ai.google.dev"),
    ("Zhipu AI (Z.ai release notes)", ("https://docs.z.ai/release-notes/new-released", "https://docs.bigmodel.cn/cn/update/new-releases"), "z.ai"),
    ("OpenAI API Changelog", "https://platform.openai.com/docs/changelog", "platform.openai.com"),
    ("Anthropic Release Notes", "https://docs.claude.com/en/release-notes/overview", "docs.claude.com"),
    ("Mistral Changelog", "https://docs.mistral.ai/getting-started/changelog", "docs.mistral.ai"),
    ("BytePlus ModelArk", "https://docs.byteplus.com/en/docs/ModelArk/1159177", "byteplus.com"),
    ("Volcano Engine Ark", "https://www.volcengine.com/docs/82379/1159177", "volcengine.com"),
    ("Alibaba Cloud Model Studio", "https://www.alibabacloud.com/help/en/model-studio/newly-released-models", "alibabacloud.com"),
    ("Tencent Cloud TokenHub", "https://cloud.tencent.com/document/product/1729/104753", "cloud.tencent.com"),
)

ARXIV_CATEGORIES = ("cs.AI", "cs.CL", "cs.CV", "cs.SD", "cs.RO")

# Independent benchmarks: verification only. A model name found on the page
# is marked as an independent result; nothing here creates an entry.
BENCHMARKS = (
    ("Artificial Analysis", "https://artificialanalysis.ai/models"),
    ("LMArena Leaderboard", "https://lmarena.ai/leaderboard"),
    ("Vals AI Benchmarks", "https://www.vals.ai/benchmarks"),
    ("SWE-bench", "https://www.swebench.com/"),
    ("SWE Atlas", "https://scale.com/leaderboard/swe_atlas"),
    ("Terminal-Bench", "https://www.tbench.ai/leaderboard"),
    ("DeepSWE", "https://www.deepswe.ai/leaderboard"),
    ("AutomationBench", "https://automationbench.com/"),
    ("Tau-Bench", "https://taubench.com/"),
    ("Artificial Analysis Speech to Speech", "https://artificialanalysis.ai/speech-to-speech"),
    ("Artificial Analysis Text to Image", "https://artificialanalysis.ai/text-to-image/arena"),
    ("Artificial Analysis Video Arena", "https://artificialanalysis.ai/text-to-video/arena"),
)

# Leaderboards read name by name: a name that was not there yesterday is a new
# entry. This is how closed models without a dated announcement are found.
BOARDS = (
    ("Artificial Analysis Music (vocals)", "https://artificialanalysis.ai/music/leaderboard/vocals"),
    ("Artificial Analysis Text to Speech", "https://artificialanalysis.ai/text-to-speech/leaderboard"),
    ("Artificial Analysis Video", "https://artificialanalysis.ai/video/leaderboard/text-to-video"),
    ("Artificial Analysis Image", "https://artificialanalysis.ai/image/leaderboard/text-to-image"),
)

# Launch headlines across news sites (Google News, last day).
PRESS_QUERIES = (
    '(launches OR releases OR unveils OR introduces) ("AI model" OR "world model" OR "language model" OR "open-source model")',
    '(launches OR releases OR unveils OR introduces) ("video model" OR "music model" OR "voice model" OR "image model" OR "3D worlds")',
    # Labs whose own pages cannot be read without a browser.
    '("Hy World" OR Hunyuan OR Kling OR Seedance OR Seedream OR Qwen OR ERNIE OR Mureka OR Hailuo) (launches OR releases OR unveils)',
)

# Local run checks: engine releases mentioning the model, and GGUF/MLX uploads.
LOCAL_ENGINES = ("ggml-org/llama.cpp", "vllm-project/vllm", "sgl-project/sglang", "ollama/ollama")
OLLAMA_LIBRARY = "https://ollama.com/search?o=newest"
LMSTUDIO_MODELS = "https://lmstudio.ai/models"
GGUF_UPLOADERS = ("unsloth", "bartowski", "ggml-org", "mradermacher", "lmstudio-community")
MLX_UPLOADER = "mlx-community"

# News: cross-checking only.
NEWS = (
    ("TechCrunch AI", "https://techcrunch.com/category/artificial-intelligence/feed/"),
    ("The Verge AI", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml"),
    ("VentureBeat AI", "https://venturebeat.com/category/ai/feed/"),
    ("Ars Technica AI", "https://arstechnica.com/ai/feed/"),
    ("9to5Google", "https://9to5google.com/feed/"),
    ("MarkTechPost", "https://www.marktechpost.com/feed/"),
)
# Listed in the brief's rules but not scanned: no public feed or API without login.
NOT_SCANNED = (
    ("Reuters Technology", "no public RSS feed"),
    ("Official X accounts", "needs a signed-in X API; announcements are read from the labs' own pages instead"),
)

# Hosts a link in the digest may point to: the official domains above, plus
# Hugging Face, GitHub, arXiv and the official docs hosts.
LINK_DOMAINS = frozenset(
    [s[3] for s in OFFICIAL] + [c[2] for c in CHANGELOGS]
    + ["huggingface.co", "github.com", "arxiv.org", "bigmodel.cn", "nvidia.com", "artificialanalysis.ai"]
)
