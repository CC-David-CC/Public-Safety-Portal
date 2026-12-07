"""Public intake and private receipt operations for the WebOS gateway."""
from __future__ import annotations
import base64, hashlib, hmac, json, re, secrets
from psycopg.rows import tuple_row
from typing import Any

MAX_ATTACHMENT = 2 * 1024 * 1024
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{40,64}$")

class PortalError(ValueError):
    status = 400
class PortalForbidden(PortalError, PermissionError):
    status = 403
class PortalNotFound(PortalError):
    status = 404
class PortalConflict(PortalError):
    status = 409

def _dbtext(value):
    return value.decode("utf-8") if isinstance(value, bytes) else value

def _hash(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()
def _text(obj, key, limit, required=False):
    value = obj.get(key, "")
    if not isinstance(value, str): raise PortalError(f"{key} must be text")
    value = value.strip()
    if required and not value: raise PortalError(f"{key} is required")
    if len(value) > limit: raise PortalError(f"{key} is too long")
    return value

def _uuid(obj, key):
    import uuid
    value = obj.get(key)
    try: return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError): raise PortalError(f"{key} must be a UUID")

def _token():
    return secrets.token_urlsafe(32)

def _attachment(obj, subject):
    item = obj.get("attachment")
    if item is None: return None
    if not isinstance(item, dict): raise PortalError("attachment must be an object")
    name = _text(item, "name", 128, True).replace("\\", "/").split("/")[-1]
    mime = item.get("mime")
    if mime not in ("image/jpeg", "image/png", "application/pdf"): raise PortalError("Attachment must be a JPEG, PNG, or PDF")
    try: data = base64.b64decode(item.get("data", ""), validate=True)
    except Exception: raise PortalError("Attachment data is invalid base64")
    if not data or len(data) > MAX_ATTACHMENT: raise PortalError("Attachment must be 1 byte to 2 MiB")
    sig = {"image/jpeg": data.startswith(b"\xff\xd8\xff"), "image/png": data.startswith(b"\x89PNG\r\n\x1a\n"), "application/pdf": data.startswith(b"%PDF-")}[mime]
    digest = _hash(data)
    if not sig or item.get("sha256") != digest.hex(): raise PortalError("Attachment type or SHA-256 does not match its bytes")
    source_path, source_hash = item.get("sourcePath"), item.get("sourceSha256")
    if source_path is not None:
        if not subject or not isinstance(source_path, str) or len(source_path) > 1024: raise PortalError("Source file attribution requires a registered user")
        if not isinstance(source_hash, str) or not hmac.compare_digest(source_hash, digest.hex()): raise PortalError("Source file hash does not match uploaded bytes")
    return (name, mime, digest, data, source_path, bytes.fromhex(source_hash) if source_path else None, subject)

def _json_digest(obj):
    return _hash(json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode())

def _authorize(cur, exercise, intake, subject, code=None):
    cur.execute("SELECT recipient FROM police.intake WHERE exercise=%s AND id=%s", (exercise, intake))
    row = cur.fetchone()
    if not row: raise PortalForbidden("Receipt unavailable")
    if subject and _dbtext(row[0]) == subject: return
    if not code or not isinstance(code,str) or not TOKEN_RE.fullmatch(code): raise PortalForbidden("Receipt unavailable")
    cur.execute("SELECT token_sha256 FROM portal.receipt WHERE exercise=%s AND intake=%s", (exercise, intake))
    token_row = cur.fetchone()
    if not token_row or not hmac.compare_digest(token_row[0], _hash(code.encode())): raise PortalForbidden("Receipt unavailable")

def _read_receipt(cur, exercise, intake):
    cur.execute("""SELECT id,call,display_label,submitted_at,title,location,statement,source,state
      FROM police.intake WHERE exercise=%s AND id=%s""", (exercise, intake))
    row = cur.fetchone()
    if not row: raise PortalNotFound("Intake was not found")
    result = dict(zip(("id","call","display_label","submitted_at","title","location","statement","source","state"), row))
    result["id"] = str(result["id"])
    result["exercise"] = str(exercise)
    for key in ("display_label","title","location","statement","source","state"):
        result[key] = _dbtext(result[key])
    for key in ("submitted_at",):
        if result[key] is not None: result[key] = result[key].isoformat()
    cur.execute("SELECT id,body,sent_at FROM portal.followup WHERE exercise=%s AND intake=%s ORDER BY sent_at", (exercise,intake))
    result["followups"] = [dict(id=str(r[0]),body=_dbtext(r[1]),sent_at=r[2].isoformat()) for r in cur.fetchall()]
    cur.execute("""SELECT r.id,r.revision,r.at,r.public_text
      FROM police.intake i JOIN police.release_draft d ON (d.exercise,d.intake)=(i.exercise,i.id)
      JOIN police.release_recipient l ON (l.exercise,l.report,l.draft)=(d.exercise,d.report,d.id)
      JOIN police.release r ON (r.exercise,r.report,r.id)=(l.exercise,l.report,l.release)
      WHERE i.exercise=%s AND i.id=%s AND i.state='accepted' ORDER BY r.at DESC LIMIT 1""", (exercise,intake))
    pub = cur.fetchone()
    result["release"] = (dict(id=str(pub[0]),revision=pub[1],at=pub[2].isoformat(),public_text=_dbtext(pub[3])) if pub else None)
    return result

def portal(db, subject, operation, request):
    """Execute one gateway operation. `db` is a DB-API connection; subject comes from gateway auth."""
    if not isinstance(request, dict): raise PortalError("Request must be an object")
    subject = subject if isinstance(subject, str) and subject else None
    with db.transaction():
      with db.cursor(row_factory=tuple_row) as cur:
        if operation == "managed-places":
            if not subject: raise PortalForbidden("Sign in to share a mapped store.")
            cur.execute("SELECT * FROM portal.manager_store_sites(%s) ORDER BY label",(subject,))
            return [dict(business=str(b),portfolio=str(p),book=k,property=v,revision=r,label=n) for b,p,k,v,r,n,lat,lon in cur.fetchall()]
        if operation == "offer-place":
            if not subject: raise PortalForbidden("Sign in to share a mapped store.")
            ex,dest=_uuid(request,"exercise"),_text(request,"destination",40,True)
            cur.execute("""INSERT INTO portal.place_offer(exercise,destination,business,portfolio,book,property,revision,label,latitude,longitude,manager)
                SELECT d.exercise,d.slug,s.business,s.portfolio,s.book,s.property,s.revision,s.label,s.latitude,s.longitude,%s
                FROM portal.manager_store_sites(%s) s JOIN portal.destination d ON d.exercise=%s AND d.slug=%s AND d.enabled
                WHERE (s.business,s.portfolio,s.book,s.property,s.revision)=(%s,%s,%s,%s,%s)
                ON CONFLICT DO NOTHING RETURNING id""",
                (subject,subject,ex,dest,_uuid(request,"business"),_uuid(request,"portfolio"),_text(request,"book",200,True),
                _text(request,"property",200,True),_text(request,"revision",200,True)))
            if not cur.fetchone():
                cur.execute("""SELECT 1 FROM portal.place_offer WHERE (exercise,destination,manager,business,portfolio,book,property,revision)
                  =(%s,%s,%s,%s,%s,%s,%s,%s)""",(ex,dest,subject,request["business"],request["portfolio"],request["book"],request["property"],request["revision"]))
                if not cur.fetchone(): raise PortalConflict("Reopen the saved store and its current property revision.")
            return {"offered":True}
        if operation == "places":
            cur.execute("""SELECT id,label,latitude,longitude FROM portal.available_place
                WHERE exercise=%s AND destination=%s ORDER BY label,id""",(_uuid(request,"exercise"),_text(request,"destination",40,True)))
            return [dict(id=str(i),label=n,latitude=str(lat),longitude=str(lon)) for i,n,lat,lon in cur.fetchall()]
        if operation == "destinations":
            cur.execute("""SELECT d.exercise,d.slug,d.label,a.mode FROM portal.destination d JOIN police.agency a USING(exercise)
              WHERE d.enabled AND NOT EXISTS (SELECT 1 FROM portal.producer p WHERE p.exercise=d.exercise AND p.source=d.slug) ORDER BY a.mode,d.label""")
            return [dict(exercise=str(r[0]),slug=_dbtext(r[1]),label=_dbtext(r[2]),mode=_dbtext(r[3])) for r in cur.fetchall()]
        if operation == "submit":
            exercise, destination = _uuid(request,"exercise"), _text(request,"destination",40,True)
            source = "resident"
            title, location, statement = _text(request,"title",160,True), _text(request,"location",240), _text(request,"statement",4000,True)
            mutation = _uuid(request,"mutation")
            attachment = _attachment(request, subject)
            data = {"exercise":exercise,"destination":destination,"source":source,"title":title,"location":location,"statement":statement,
                    "recipient":subject,"attachment_sha256":attachment[2].hex() if attachment else None}
            place = _uuid(request,"place") if request.get("place") else None
            if place: data["place"] = place
            digest = _json_digest(data)
            cur.execute("SELECT 1 FROM portal.destination WHERE exercise=%s AND slug=%s AND enabled AND NOT EXISTS (SELECT 1 FROM portal.producer p WHERE p.exercise=portal.destination.exercise AND p.source=portal.destination.slug)",(exercise,destination))
            if not cur.fetchone(): raise PortalNotFound("This intake destination is unavailable")
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",(f"intake:{exercise}:{mutation}",))
            cur.execute("SELECT id,payload_sha256 FROM police.intake WHERE exercise=%s AND mutation=%s",(exercise,mutation))
            prior=cur.fetchone()
            if prior:
                if not hmac.compare_digest(prior[1],digest): raise PortalConflict("Submission key was already used for different content")
                code = request.get("receipt_code") if subject is None else None
                if code is not None:
                    if not isinstance(code,str) or not TOKEN_RE.fullmatch(code): raise PortalError("Receipt code is invalid")
                    cur.execute("SELECT token_sha256 FROM portal.receipt WHERE exercise=%s AND intake=%s",(exercise,prior[0]))
                    token_row=cur.fetchone()
                    if not token_row or not hmac.compare_digest(token_row[0],_hash(code.encode())): raise PortalForbidden("Receipt code does not match this submission")
                return {"id":str(prior[0]),"receipt_code":code,"replayed":True}
            if place:
                cur.execute("SELECT label FROM portal.available_place WHERE (exercise,destination,id)=(%s,%s,%s)",(exercise,destination,place))
                chosen=cur.fetchone()
                if not chosen: raise PortalConflict("Choose a current mapped place in this destination.")
                if not location: location=chosen[0]
            code = None
            if subject is None:
                code = request.get("receipt_code") or _token()
                if not isinstance(code,str) or not TOKEN_RE.fullmatch(code): raise PortalError("Receipt code is invalid")
            intake = _uuid({"id":_tokenized_uuid()},"id")
            cur.execute("""INSERT INTO police.intake(exercise,id,recipient,display_label,title,location,statement,source,mutation,payload_sha256)
              VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
              (exercise,intake,subject,_text(request,"display_label",120) or ("Registered resident" if subject else "Anonymous"),title,location,statement,source,mutation,digest))
            if place: cur.execute("INSERT INTO portal.intake_place VALUES (%s,%s,%s)",(exercise,intake,place))
            if code: cur.execute("INSERT INTO portal.receipt(exercise,intake,token_sha256) VALUES(%s,%s,%s)",(exercise,intake,_hash(code.encode())))
            if attachment:
                cur.execute("""INSERT INTO portal.attachment(exercise,intake,filename,mime,sha256,content,source_path,source_sha256,uploaded_by)
                  VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",(exercise,intake,*attachment))
            return {"id":intake,"receipt_code":code,"replayed":False}
        if operation in ("receipt","review"):
            intake=_uuid(request,"intake")
            if request.get("exercise") is None:
                cur.execute("SELECT exercise FROM police.intake WHERE id=%s",(intake,))
                found=cur.fetchone()
                if not found: raise PortalForbidden("Receipt unavailable")
                exercise=str(found[0])
            else:
                exercise=_uuid(request,"exercise")
            _authorize(cur,exercise,intake,subject,request.get("receipt_code"))
            return _read_receipt(cur,exercise,intake)
        if operation == "my-intakes":
            if not subject: raise PortalForbidden("Sign in to view your submissions")
            cur.execute("SELECT exercise,id FROM police.intake WHERE recipient=%s ORDER BY submitted_at DESC LIMIT 100",(subject,))
            return [_read_receipt(cur,str(r[0]),str(r[1])) for r in cur.fetchall()]
        if operation == "follow-up":
            exercise,intake=_uuid(request,"exercise"),_uuid(request,"intake")
            _authorize(cur,exercise,intake,subject,request.get("receipt_code"))
            body, mutation=_text(request,"body",2000,True),_uuid(request,"mutation")
            digest=_hash(body.encode())
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",(f"followup:{exercise}:{intake}:{mutation}",))
            cur.execute("SELECT id,payload_sha256 FROM portal.followup WHERE exercise=%s AND intake=%s AND mutation=%s",(exercise,intake,mutation))
            row=cur.fetchone()
            if row:
                if not hmac.compare_digest(row[1],digest): raise PortalConflict("Follow-up key was already used for different content")
                return {"id":str(row[0]),"replayed":True}
            cur.execute("INSERT INTO portal.followup(exercise,intake,mutation,payload_sha256,body) VALUES(%s,%s,%s,%s,%s) RETURNING id",(exercise,intake,mutation,digest,body))
            return {"id":str(cur.fetchone()[0]),"replayed":False}
        raise PortalError("Unknown portal operation")

def _tokenized_uuid():
    import uuid
    return str(uuid.uuid4())

def ingest_producer(db, bearer, request):
    """Local producer ingress: caller must enforce loopback transport and bearer auth."""
    if not isinstance(bearer,str) or len(bearer)>512: raise PortalForbidden("Invalid producer credential")
    if not isinstance(request,dict): raise PortalError("Request must be an object")
    source=_text(request,"source",40,True); event_key=_text(request,"event_key",160,True)
    title,location,statement=_text(request,"title",160,True),_text(request,"location",240),_text(request,"statement",4000,True)
    mutation=_uuid(request,"mutation") if request.get("mutation") else None
    with db.transaction():
      with db.cursor(row_factory=tuple_row) as cur:
        cur.execute("SELECT exercise,source FROM portal.producer WHERE secret_sha256=%s AND source=%s AND enabled",(_hash(bearer.encode()),source))
        producer=cur.fetchone()
        if not producer: raise PortalForbidden("Invalid producer credential")
        exercise,source=str(producer[0]),_dbtext(producer[1])
        digest=_json_digest({"exercise":exercise,"source":source,"event_key":event_key,"title":title,"location":location,"statement":statement})
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",(f"producer:{exercise}:{source}:{event_key}",))
        cur.execute("SELECT intake,payload_sha256 FROM portal.producer_event WHERE exercise=%s AND source=%s AND event_key=%s",(exercise,source,event_key))
        prior=cur.fetchone()
        if prior:
            if not hmac.compare_digest(prior[1],digest): raise PortalConflict("Producer event key was already used for different content")
            return {"id":str(prior[0]),"replayed":True}
        import uuid
        intake=str(uuid.uuid4()); mutation=mutation or str(uuid.uuid5(uuid.NAMESPACE_URL,f"portal:{exercise}:{source}:{event_key}"))
        cur.execute("INSERT INTO police.intake(exercise,id,recipient,display_label,title,location,statement,source,mutation,payload_sha256) VALUES(%s,%s,NULL,%s,%s,%s,%s,%s,%s,%s)",
                    (exercise,intake,f"{source.title()} service",title,location,statement,source,mutation,digest))
        cur.execute("INSERT INTO portal.producer_event(exercise,source,event_key,intake,payload_sha256) VALUES(%s,%s,%s,%s,%s)",(exercise,source,event_key,intake,digest))
        return {"id":intake,"replayed":False}
