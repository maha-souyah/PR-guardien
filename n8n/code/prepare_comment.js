// Node "Prepare comment" - finds an earlier PR Guardian comment so it is updated instead of duplicated.
const report = $('Build report').first().json;
const MARKER = '<!-- pr-guardian-report -->';
const previous = $('Find previous report').all()
  .map((i) => i.json)
  .find((c) => c && typeof c.body === 'string' && c.body.includes(MARKER));
return [{ json: { ...report, comment_id: previous ? previous.id : null } }];
