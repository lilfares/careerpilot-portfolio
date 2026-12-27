"""Small isolated bridge to an existing DDGS installation. No secret or chat data is read."""
import json
import sys


def main():
    from ddgs import DDGS
    params = json.loads(sys.stdin.buffer.read(8192))
    rows = DDGS(timeout=9).text(params["query"], max_results=params["limit"], safesearch="moderate")
    sys.stdout.buffer.write(json.dumps(list(rows), ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    main()
