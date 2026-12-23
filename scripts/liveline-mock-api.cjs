// Local visual-check fixture only. Never deploy this server or use it as production data.
const http = require('node:http');
const day = 86400000;
const counts = [1, 0, 0, 0, 2, 8, 7, 4, 3, 9, 0, 1, 0, 0, 2, 3, 2, 11, 6, 3, 4, 9, 16, 23, 2, 0, 0, 4, 10, 5];
http.createServer((request, response) => {
  const url = new URL(request.url, 'http://127.0.0.1:8124');
  response.setHeader('Content-Type', 'application/json');
  response.setHeader('Cache-Control', 'no-store');
  if (url.pathname !== '/api/public/insights') { response.writeHead(404); return response.end('{}'); }
  const fixture = url.searchParams.get('token') || 'visitors';
  if (fixture === 'revoked') { response.writeHead(404); return response.end(JSON.stringify({ detail: 'These analytics are private.' })); }
  if (fixture === 'error') { response.writeHead(503); return response.end(JSON.stringify({ detail: 'Fixture error' })); }
  const days = [7, 30, 90].includes(Number(url.searchParams.get('days'))) ? Number(url.searchParams.get('days')) : 30;
  const today = Math.floor(Date.now() / day) * day;
  let series = Array.from({ length: days }, (_, index) => {
    const value = fixture === 'zero' ? 0 : counts[index % counts.length];
    const values = fixture === 'pageviews' ? { pageviews: value * 7 } : { visitors: value, pageviews: value * 7 };
    return { date: new Date(today - (days - 1 - index) * day).toISOString().slice(0, 10), ...values };
  });
  if (fixture === 'single') series = series.slice(-1);
  if (fixture === 'gaps') series = series.filter((_, index) => index !== days - 4);
  if (fixture === 'past') series = series.slice(0, -1);
  if (fixture === 'no-history') series = undefined;
  const metrics = fixture === 'pageviews' ? { pageviews: 1996 } : fixture === 'zero' ? { visitors: 0, pageviews: 0 } : { visitors: 63, pageviews: 1996 };
  response.end(JSON.stringify({ fixture: true, metrics, realtime: { active_visitors: fixture === 'zero' ? 0 : 2 }, series, days, timezone: 'UTC', generated_at: new Date().toISOString(), refresh_interval_seconds: 15 }));
}).listen(8124, '127.0.0.1', () => console.log('LOCAL FIXTURE ONLY: http://127.0.0.1:8124/api/public/insights'));
