CREATE FUNCTION portal.manager_store_sites(who text)
RETURNS TABLE(business uuid,portfolio uuid,book text,property text,revision text,label text,latitude numeric,longitude numeric)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT l.business,l.portfolio,l.book,l.property,p.revision,p.property->>'name',
   (p.property#>>'{coordinates,latitude}')::numeric,(p.property#>>'{coordinates,longitude}')::numeric
 FROM webos_earthcraft.store_link l JOIN webos_teams.member m
 ON (m.business,m.subject,m.role)=(l.business,l.manager,'manager')
 JOIN webos_earthcraft.store_properties(who) p ON (p.portfolio,p.book,p.property->>'id')=(l.portfolio,l.book,l.property)
 WHERE l.manager=who AND p.property#>>'{coordinates,latitude}' IS NOT NULL
 AND p.property#>>'{coordinates,longitude}' IS NOT NULL
$$;
REVOKE ALL ON FUNCTION portal.manager_store_sites(text) FROM PUBLIC;
CREATE TABLE portal.place_offer (
 exercise uuid, destination text, id uuid DEFAULT gen_random_uuid(), business uuid NOT NULL,
 portfolio uuid NOT NULL, book text NOT NULL, property text NOT NULL, revision text NOT NULL,
 label text NOT NULL, latitude numeric NOT NULL CHECK(latitude BETWEEN -90 AND 90),
 longitude numeric NOT NULL CHECK(longitude BETWEEN -180 AND 180), manager text NOT NULL,
 offered_at timestamptz NOT NULL DEFAULT clock_timestamp(),PRIMARY KEY(exercise,id),
 UNIQUE(exercise,destination,business,portfolio,book,property,revision),
 FOREIGN KEY(exercise,destination) REFERENCES portal.destination
);
CREATE TABLE portal.place_decision (
 exercise uuid,offer uuid,accepted boolean NOT NULL,reviewer text NOT NULL,
 decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),PRIMARY KEY(exercise,offer),
 FOREIGN KEY(exercise,offer) REFERENCES portal.place_offer,
 FOREIGN KEY(exercise,reviewer) REFERENCES police.seat
);
CREATE VIEW portal.available_place AS SELECT DISTINCT ON (o.exercise,o.destination,o.business,o.portfolio,o.book,o.property)
 o.* FROM portal.place_offer o JOIN portal.place_decision d ON (o.exercise,o.id)=(d.exercise,d.offer)
 JOIN portal.destination dest ON (dest.exercise,dest.slug)=(o.exercise,o.destination)
 WHERE d.accepted AND dest.enabled ORDER BY o.exercise,o.destination,o.business,o.portfolio,o.book,o.property,o.offered_at DESC;
CREATE TABLE portal.intake_place (
 exercise uuid,intake uuid,offer uuid NOT NULL,PRIMARY KEY(exercise,intake),
 FOREIGN KEY (exercise,intake) REFERENCES police.intake(exercise,id),
 FOREIGN KEY (exercise,offer) REFERENCES portal.place_offer
);
CREATE VIEW portal.incident_place AS SELECT i.exercise,i.call,p.intake,o.id AS offer,o.business,o.portfolio,
 o.book,o.property,o.revision,o.label,o.latitude,o.longitude
 FROM portal.intake_place p JOIN police.intake i ON (i.exercise,i.id)=(p.exercise,p.intake)
 JOIN portal.place_offer o ON (o.exercise,o.id)=(p.exercise,p.offer) WHERE i.call IS NOT NULL;
