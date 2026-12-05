#!/usr/bin/env python3
"""Anchor each daily snapshot on Solana.

Writes the SHA-256 of docs/data/daily/<date>.json into a Solana Memo
transaction, then records the signature in docs/data/onchain.json. Anyone can
re-hash the published file and compare it with the memo on the explorer, so
the numbers cannot be quietly edited later.

Env (never commit these):
  SOLANA_MEMO_KEY  base58 secret key of a small, dedicated fee wallet
  SOLANA_RPC_URL   optional, defaults to public mainnet

Needs: pip install solders
Usage: python memo.py [--date YYYY-MM-DD]
"""
import argparse
import base64
import datetime as dt
import hashlib
import os
import sys
import time

from radar import HERE, http_json, load_dotenv, read_json, write_json

MEMO_PROGRAM = "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"
DATA = os.path.join(HERE, "docs", "data")
CRLF, LF = bytes([13, 10]), bytes([10])


def rpc(url, method, params):
    r = http_json(url, body={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    if "error" in r:
        raise RuntimeError(f"{method}: {r['error']}")
    return r["result"]


def file_hash(path):
    """SHA-256 of the file as published: LF line endings, whatever the local OS wrote."""
    with open(path, "rb") as f:
        return hashlib.sha256(f.read().replace(CRLF, LF)).hexdigest()


def memo_text(date, digest_hex):
    return f"long-tail-radar | solana day-one survivors | {date} | daily/{date}.json | sha256:{digest_hex}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=dt.datetime.now(dt.timezone.utc).date().isoformat())
    args = ap.parse_args()

    load_dotenv()
    key = os.environ.get("SOLANA_MEMO_KEY", "").strip()
    if not key:
        print("SOLANA_MEMO_KEY not set, skipping onchain anchor", file=sys.stderr)
        return
    url = os.environ.get("SOLANA_RPC_URL") or "https://api.mainnet-beta.solana.com"

    path = os.path.join(DATA, "daily", f"{args.date}.json")
    if not os.path.exists(path):
        print(f"no snapshot for {args.date}, skipping", file=sys.stderr)
        return
    log = read_json(os.path.join(DATA, "onchain.json"), [])
    if any(e["date"] == args.date for e in log):
        print(f"{args.date} already anchored", file=sys.stderr)
        return

    digest_hex = file_hash(path)
    text = memo_text(args.date, digest_hex)

    from solders.hash import Hash
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.message import Message
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction

    kp = Keypair.from_base58_string(key)
    ix = Instruction(Pubkey.from_string(MEMO_PROGRAM), text.encode(),
                     [AccountMeta(kp.pubkey(), is_signer=True, is_writable=False)])
    bh = rpc(url, "getLatestBlockhash", [{"commitment": "finalized"}])["value"]["blockhash"]
    tx = Transaction([kp], Message([ix], kp.pubkey()), Hash.from_string(bh))
    sig = rpc(url, "sendTransaction", [base64.b64encode(bytes(tx)).decode(),
                                       {"encoding": "base64", "preflightCommitment": "confirmed"}])

    status = None
    for _ in range(30):
        time.sleep(2)
        st = rpc(url, "getSignatureStatuses", [[sig]])["value"][0]
        if st and st.get("confirmationStatus") in ("confirmed", "finalized"):
            status = st
            break
    if not status or status.get("err"):
        raise SystemExit(f"memo tx not confirmed: {sig} {status}")

    log.append({"date": args.date, "file": f"daily/{args.date}.json", "sha256": digest_hex,
                "memo": text, "signature": sig, "slot": status.get("slot"),
                "signer": str(kp.pubkey())})
    write_json(os.path.join(DATA, "onchain.json"), log)
    print(f"anchored {args.date}: {sig}", file=sys.stderr)


if __name__ == "__main__":
    main()
