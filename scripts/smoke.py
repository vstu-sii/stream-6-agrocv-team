"""Run against the default Compose web port, without a browser."""

import argparse
import io
import time
from pathlib import Path
from uuid import uuid4

import httpx
from PIL import Image


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8090")
    parser.add_argument("--host-photo", type=Path, help="Real host integration with a control PNG")
    args = parser.parse_args()
    mode = "host" if args.host_photo else "mock"
    with httpx.Client(base_url=args.url, trust_env=False) as client:
        page = client.get("/").raise_for_status().text
        assert "AgroCV" in page and 'id="scenario"' not in page
        assert "scenario" not in client.get("/main.js").raise_for_status().text
        assert client.get("/readyz").raise_for_status().json()["mode"] == mode
        assert len(client.get("/v1/drugs").raise_for_status().json()) >= 5
        client.post("/v1/session").raise_for_status()
        photo = io.BytesIO()
        Image.new("RGB", (40, 40), "green").save(photo, "PNG")
        response = client.post(
            "/v1/diagnoses?request_id=" + str(uuid4()),
            content=args.host_photo.read_bytes() if args.host_photo else photo.getvalue(),
            headers={"Content-Type": "image/png"},
        )
        assert response.status_code == 202, response.text
        uid = response.json()["id"]
        url = "/v1/diagnoses/" + uid
        for _ in range(4600 if args.host_photo else 60):
            row = client.get(url).raise_for_status().json()
            if row["state"] != "running":
                break
            time.sleep(0.25)
        assert row["state"] == "completed" and row["result"], row
        if mode == "mock":
            assert row["source"] == "crop" and row["mode"] == "mock", row
        else:
            assert row["mode"] == "qwen3-vl-4b-nf4", row
        client.post(url + "/feedback", json={"helpful": True}).raise_for_status()
        assert "AgroCV" in client.get("/ops/").raise_for_status().text
        ops = client.get("/v1/ops").raise_for_status().json()
        trace = next(row for row in ops["traces"] if row["id"] == uid)
        assert trace["state"] == row["source"] and trace["spans"]
        if args.host_photo and (
            row["source"] != "crop" or sum(bool(s["usage"]) for s in trace["spans"]) != 2
        ):
            raise RuntimeError(f"Incomplete host control run: {uid}, {trace['alerts']}")
        print(uid)


if __name__ == "__main__":
    main()
