// Pala consent policies (Cedar, AWS open source).
// Only the owner of a field, or someone the owner shared it with, may view it.
// Only the owner may change who it is shared with, and only the owner may report what happened
// in the morning (the outcome that feeds the accuracy scoreboard).

permit (
  principal,
  action == Action::"view",
  resource
)
when { resource.owner == principal || resource.viewers.contains(principal) };

permit (
  principal,
  action == Action::"share",
  resource
)
when { resource.owner == principal };

permit (
  principal,
  action == Action::"report",
  resource
)
when { resource.owner == principal };
