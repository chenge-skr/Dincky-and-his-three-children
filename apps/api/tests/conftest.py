"""测试隔离：即使本地 .env 填了真实 key，也强制走离线路径，避免测试花钱/依赖网络。"""
import os

os.environ.setdefault("DEEPSEEK_API_KEY", "")
os.environ.setdefault("SEARCH_PROVIDER", "")
os.environ.setdefault("TAVILY_API_KEY", "")
os.environ.setdefault("BOCHA_API_KEY", "")
os.environ.setdefault("SERPER_API_KEY", "")
os.environ.setdefault("KEYLESS_SEARCH", "0")
os.environ.setdefault("OFFLINE_MODE", "1")
