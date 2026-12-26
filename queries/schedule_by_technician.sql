-- Tomorrow's schedule by technician.
-- Run: psql "$POSTGRES_URL" -v day="'2026-12-29'" -f queries/schedule_by_technician.sql
SELECT t.name                                 AS technician,
       ts.slot,
       COALESCE(s.status, 'open')             AS slot_status,
       v.id                                   AS visit,
       c.name                                 AS customer,
       v.appliance,
       v.problem,
       c.address || COALESCE(' (near ' || v.landmark || ')', '') AS address,
       s.reason
FROM technicians t
JOIN technician_slots ts ON ts.technician_id = t.id
LEFT JOIN schedule s     ON s.technician_id = t.id AND s.slot = ts.slot AND s.service_date = :day
LEFT JOIN visits v       ON v.id = s.visit_id
LEFT JOIN customers c    ON c.id = v.customer_id
ORDER BY t.name, ts.slot;
