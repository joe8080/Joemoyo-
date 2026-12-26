-- SCIP staging · Phase 1 · step 01 · postcode join
-- Applied to worthing (scip_staging only) on 2026-12-26 as migration
--   scip_staging_p1_01_postcode_reference_and_premises_geo
--
-- Finding: 72 of 100 premises failed to join public.postcodes_master. The cause is
-- source coverage, not formatting: the master holds only 907 postcodes and lacks 40
-- postcodes the premises use. Normalising case and spaces changes nothing (28 -> 28).
-- All 40 were looked up in the ONS Postcode Directory (via OpenPostcodes, free, OGL v3.0):
-- all live, all in Worthing (E07000229).
-- Fix: a staging reference table for the missing postcodes, a normalised join key, and a
-- map view that returns every premises row with explicit flags. public.* is not modified.

set local lock_timeout = '5s';

create or replace function scip_staging.norm_postcode(p text)
returns text language sql immutable parallel safe set search_path = ''
as $$ select nullif(upper(regexp_replace(coalesce(p,''), '[^A-Za-z0-9]', '', 'g')), '') $$;
comment on function scip_staging.norm_postcode(text) is 'Join key for UK postcodes: upper case, all spaces and punctuation removed. BN11 2QS, bn112qs and "BN11  2QS " all give BN112QS.';

create table scip_staging.postcode_reference (
  postcode_key text primary key check (postcode_key ~ '^[A-Z]{1,2}[0-9][A-Z0-9]?[0-9][A-Z]{2}$'),
  postcode text not null,
  latitude double precision check (latitude between 49 and 61),
  longitude double precision check (longitude between -9 and 2),
  local_authority text,
  local_authority_code text,
  ward text,
  ward_code text,
  lookup_status text not null check (lookup_status in ('live','not_found','invalid')),
  source text not null,
  source_url text,
  licence text,
  checked_on date not null,
  recorded_by text not null,
  created_at timestamptz not null default now(),
  check (lookup_status <> 'live' or (latitude is not null and longitude is not null and local_authority is not null))
);
comment on table scip_staging.postcode_reference is 'Staging supplement to public.postcodes_master, which holds only 907 postcodes. Holds ONS postcode centroids, ward and local authority for postcodes used by SCIP premises that the master lacks. Local authority here is the authority for Worthing vs Adur separation. public.postcodes_master is not modified.';

insert into scip_staging.postcode_reference
  (postcode_key, postcode, latitude, longitude, local_authority, local_authority_code, ward, ward_code, lookup_status, source, source_url, licence, checked_on, recorded_by)
select scip_staging.norm_postcode(v.pc), v.pc, v.lat, v.lng, 'Worthing', 'E07000229', v.ward,
       case v.ward when 'Selden' then 'E05007705' when 'Central' then 'E05007696' when 'Gaisford' then 'E05007698' when 'Broadwater' then 'E05007694' when 'Offington' then 'E05007703' end,
       'live', 'ONS Postcode Directory via OpenPostcodes', 'https://openpostcodes.uk/' || replace(v.pc,' ','%20'), 'Open Government Licence v3.0', date '2026-12-26', 'ENG (Claude Code session, 2026-12-26)'
from (values
 ('BN11 2AG',50.820019,-0.356955,'Selden'),('BN11 2BN',50.813682,-0.358413,'Selden'),('BN11 2DB',50.815097,-0.366355,'Central'),
 ('BN11 2DF',50.815917,-0.360038,'Selden'),('BN11 2EN',50.812361,-0.359779,'Selden'),('BN11 2FG',50.810999,-0.362737,'Central'),
 ('BN11 2NQ',50.819425,-0.351794,'Selden'),('BN11 2NR',50.817484,-0.350003,'Selden'),('BN11 2NW',50.816903,-0.351514,'Selden'),
 ('BN11 2QJ',50.820434,-0.353860,'Selden'),('BN11 2QL',50.819693,-0.352920,'Selden'),('BN11 2QS',50.818116,-0.352096,'Selden'),
 ('BN11 2QX',50.814346,-0.351320,'Selden'),('BN11 2RU',50.820165,-0.346884,'Selden'),('BN11 2RZ',50.819308,-0.346701,'Selden'),
 ('BN11 2SA',50.818336,-0.343485,'Selden'),('BN11 3AY',50.809974,-0.370424,'Central'),('BN11 3DF',50.811799,-0.369125,'Central'),
 ('BN11 3DL',50.811579,-0.369431,'Central'),('BN11 3PT',50.810126,-0.368445,'Central'),('BN14 8AH',50.823317,-0.373409,'Gaisford'),
 ('BN14 8AQ',50.827286,-0.357580,'Broadwater'),('BN14 8BX',50.819228,-0.370442,'Gaisford'),('BN14 8LB',50.823189,-0.359186,'Broadwater'),
 ('BN14 8NA',50.822486,-0.352680,'Broadwater'),('BN14 8ND',50.824926,-0.359239,'Broadwater'),('BN14 8NL',50.829096,-0.362842,'Broadwater'),
 ('BN14 8NP',50.823910,-0.357954,'Broadwater'),('BN14 8NQ',50.829505,-0.365057,'Broadwater'),('BN14 8NT',50.828070,-0.360208,'Broadwater'),
 ('BN14 8NW',50.825560,-0.356377,'Broadwater'),('BN14 8PN',50.829940,-0.363423,'Broadwater'),('BN14 8PQ',50.830222,-0.363597,'Broadwater'),
 ('BN14 8SA',50.828389,-0.356704,'Broadwater'),('BN14 9AW',50.827602,-0.369241,'Gaisford'),('BN14 9BY',50.828813,-0.375404,'Gaisford'),
 ('BN14 9DA',50.828657,-0.374586,'Broadwater'),('BN14 9DB',50.829286,-0.375175,'Broadwater'),('BN14 9FB',50.835951,-0.364945,'Offington'),
 ('BN14 9LA',50.836568,-0.364696,'Offington')
) as v(pc, lat, lng, ward)
on conflict (postcode_key) do nothing;

alter table scip_staging.postcode_reference enable row level security;
revoke all on scip_staging.postcode_reference from public;
grant select, insert, update on scip_staging.postcode_reference to scip_research_role, scip_verifier_role;
create policy scip_research_select on scip_staging.postcode_reference for select to scip_research_role using (true);
create policy scip_research_insert on scip_staging.postcode_reference for insert to scip_research_role with check (true);
create policy scip_research_update on scip_staging.postcode_reference for update to scip_research_role using (true) with check (true);
create policy scip_verifier_select on scip_staging.postcode_reference for select to scip_verifier_role using (true);
create policy scip_verifier_insert on scip_staging.postcode_reference for insert to scip_verifier_role with check (true);
create policy scip_verifier_update on scip_staging.postcode_reference for update to scip_verifier_role using (true) with check (true);
create trigger trg_audit_postcode_reference after insert or update on scip_staging.postcode_reference
  for each row execute function scip_staging.log_change_history();

create view scip_staging.v_premises_geo with (security_invoker = true) as
select
  p.slug,
  p.trading_name,
  p.category,
  p.address,
  p.postcode,
  scip_staging.norm_postcode(p.postcode) as postcode_key,
  (m.postcode is not null) as in_postcode_master,
  (r.postcode_key is not null) as in_staging_postcode_reference,
  case when m.postcode is not null then 'public.postcodes_master'
       when r.postcode_key is not null then 'scip_staging.postcode_reference'
       else 'unmatched' end as postcode_match_source,
  (m.postcode is not null or r.postcode_key is not null) as postcode_matched,
  coalesce(r.local_authority, e.district) as local_authority,
  case when coalesce(r.local_authority, e.district) in ('Worthing','Adur') then coalesce(r.local_authority, e.district)
       when coalesce(r.local_authority, e.district) is null then 'unknown'
       else 'other' end as district_group,
  case when r.local_authority is not null then 'ONS (staging postcode_reference)'
       when e.district is not null then 'public._postcode_enrichment_staging'
       else null end as local_authority_basis,
  coalesce(r.ward, m.ward::text, e.ward) as ward,
  p.latitude,
  p.longitude,
  (p.latitude is null or p.longitude is null) as missing_coordinates,
  (p.location_basis ilike 'postcode estimate%') as coordinates_are_postcode_estimate,
  p.location_basis,
  coalesce(m.latitude::double precision, r.latitude) as postcode_centroid_latitude,
  coalesce(m.longitude::double precision, r.longitude) as postcode_centroid_longitude,
  (coalesce(m.latitude::double precision, r.latitude) is null) as postcode_centroid_missing,
  p.checked_on,
  p.review_due,
  p.source_url
from public.trading_premises p
left join lateral (
  select mm.postcode, mm.latitude, mm.longitude, mm.ward
  from public.postcodes_master mm
  where scip_staging.norm_postcode(mm.postcode) = scip_staging.norm_postcode(p.postcode)
  limit 1) m on true
left join scip_staging.postcode_reference r
  on r.postcode_key = scip_staging.norm_postcode(p.postcode) and r.lookup_status = 'live'
left join lateral (
  select ee.district, ee.ward
  from public._postcode_enrichment_staging ee
  where scip_staging.norm_postcode(ee.postcode) = scip_staging.norm_postcode(p.postcode)
  limit 1) e on true;
comment on view scip_staging.v_premises_geo is 'Map feed for trading premises. Every premises row is returned (left joins only): nothing is dropped for a missing postcode match or missing coordinates. Use missing_coordinates, postcode_matched and district_group as explicit flags. Coordinates marked coordinates_are_postcode_estimate are postcode centroids, not surveyed building positions.';

create view scip_staging.v_premises_district_totals with (security_invoker = true) as
select district_group,
       count(*) as premises,
       count(*) filter (where postcode_matched) as postcode_matched,
       count(*) filter (where not postcode_matched) as postcode_unmatched,
       count(*) filter (where missing_coordinates) as missing_coordinates,
       count(*) filter (where coordinates_are_postcode_estimate) as postcode_estimate_coordinates
from scip_staging.v_premises_geo
group by district_group;
comment on view scip_staging.v_premises_district_totals is 'Premises counts kept separate for Worthing, Adur, other authorities and unknown. Never add Worthing and Adur together for a market-size claim.';

revoke all on scip_staging.v_premises_geo, scip_staging.v_premises_district_totals from public;
grant select on scip_staging.v_premises_geo, scip_staging.v_premises_district_totals to scip_research_role, scip_verifier_role;
