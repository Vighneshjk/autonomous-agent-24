"""
Web search tool using DuckDuckGo — no API key required.
Retries up to 3 times on failure.
"""
from duckduckgo_search import DDGS
from tenacity import retry, stop_after_attempt, wait_fixed


@retry(stop=stop_after_attempt(3), wait=wait_fixed(2))
def web_search(query: str, max_results: int = 5) -> str:
    """Search the web and return formatted results."""
    with DDGS() as ddgs:
        results = list(ddgs.text(query, max_results=max_results))
    if not results:
        return "No results found."
    return "\n\n".join(
        f"[{r['title']}]\n{r['href']}\n{r['body']}" for r in results
    )
