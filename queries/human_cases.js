// Cases sent to a human, urgent first.
// Run: mongosh "$MONGO_URL/repair" --quiet queries/human_cases.js
db.decision_logs
  .find(
    { sent_to_human: true },
    { _id: 0, visit_id: 1, customer: 1, "human.code": 1, "human.urgency": 1, reason: 1, case_status: 1 }
  )
  .sort({ "human.urgency": 1, created_at: 1 })
  .forEach((c) => printjson(c));
