"""Provision public destinations and loopback producer credentials."""
import argparse, hashlib, secrets, os
import psycopg

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--dsn",default=os.environ.get("PORTAL_DSN"))
    sub=parser.add_subparsers(dest="command",required=True)
    d=sub.add_parser("destination"); d.add_argument("exercise"); d.add_argument("slug"); d.add_argument("label"); d.add_argument("--enable",action="store_true")
    p=sub.add_parser("producer"); p.add_argument("exercise"); p.add_argument("source"); p.add_argument("label")
    args=parser.parse_args()
    if not args.dsn: parser.error("set PORTAL_DSN or pass --dsn")
    with psycopg.connect(args.dsn) as db:
      with db.cursor() as cur:
        if args.command=="destination":
            cur.execute("""INSERT INTO portal.destination(exercise,slug,label,enabled) VALUES(%s,%s,%s,%s)
              ON CONFLICT(exercise,slug) DO UPDATE SET label=excluded.label,enabled=excluded.enabled""",(args.exercise,args.slug,args.label,args.enable))
            print(f"Configured {args.slug}; enabled={args.enable}")
        else:
            # Producer uses a separately hidden destination slug/source.
            cur.execute("""INSERT INTO portal.destination(exercise,slug,label,enabled) VALUES(%s,%s,%s,false)
              ON CONFLICT(exercise,slug) DO UPDATE SET label=excluded.label""",(args.exercise,args.source,args.label))
            token=secrets.token_urlsafe(32)
            cur.execute("""INSERT INTO portal.producer(exercise,source,label,secret_sha256) VALUES(%s,%s,%s,%s)
              ON CONFLICT(exercise,source) DO UPDATE SET label=excluded.label,secret_sha256=excluded.secret_sha256,enabled=true""",
              (args.exercise,args.source,args.label,hashlib.sha256(token.encode()).digest()))
            print("Producer bearer (shown once): " + token)
            print(f"Loopback source: {args.source}")
if __name__=="__main__": main()
