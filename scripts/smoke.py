"""Run against the default Compose web port, without a browser."""

import argparse
import io
import time
from uuid import uuid4

import httpx
from PIL import Image


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8090")
    args = parser.parse_args()
    with httpx.Client(base_url=args.url, trust_env=False) as client:
        page = client.get("/").raise_for_status().text
        assert "AgroCV" in page and 'id="scenario"' not in page
        assert "scenario" not in client.get("/main.js").raise_for_status().text
        assert client.get("/readyz").raise_for_status().json()["mode"] == "mock"
        assert len(client.get("/v1/drugs").raise_for_status().json()) >= 5
        client.post("/v1/session").raise_for_status()
        photo = io.BytesIO()
        Image.new("RGB", (40, 40), "green").save(photo, "PNG")
        response = client.post(
            "/v1/diagnoses?request_id=" + str(uuid4()),
            content=photo.getvalue(),
            headers={"Content-Type": "image/png"},
        )
        assert response.status_code == 202, response.text
        url = "/v1/diagnoses/" + response.json()["id"]
        for _ in range(60):
            row = client.get(url).raise_for_status().json()
            if row["state"] != "running":
                break
            time.sleep(0.25)
        assert row["source"] == "crop" and row["state"] == "completed", row
        client.post(url + "/feedback", json={"helpful": True}).raise_for_status()
        print("OK", url, row["state"], row["source"])


if __name__ == "__main__":
    main()
