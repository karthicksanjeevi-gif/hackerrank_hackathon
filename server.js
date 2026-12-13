import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { spawn } from 'node:child_process';

const PORT = 3000;
const HOST = '0.0.0.0';
const ROOT = process.cwd();
const PUBLIC_DIR = path.join(ROOT, 'public');

const MANIFEST_ITEMS = [
  'dataset/marketing_requests.csv',
  'dataset/sample_marketing_requests.csv',
  'dataset/sample_output.csv',
  'dataset/campaign_briefs',
  'dataset/media',
  'dataset/case_scopes.sqlite',
  'dataset/ad_limits.sqlite',
  'dataset/ads.sqlite',
  'dataset/delivery_report.sqlite',
  'dataset/outcome_reports.sqlite',
  'dataset/secondary_reports.sqlite',
  'dataset/ab_tests.sqlite',
  'dataset/video_segment_metrics.sqlite',
  'output.csv',
  'code/evaluation/evaluation.md',
  'code/evaluation/usage_report.md',
  'code.zip',
  'chat_transcript.zip',
];

function sendJson(res, statusCode, data) {
  res.writeHead(statusCode, { 'Content-Type': 'application/json; charset=utf-8' });
  res.end(JSON.stringify(data));
}

function readJsonBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    req.on('data', (c) => chunks.push(c));
    req.on('end', () => {
      try {
        const raw = Buffer.concat(chunks).toString('utf-8');
        resolve(raw ? JSON.parse(raw) : {});
      } catch (err) {
        reject(err);
      }
    });
    req.on('error', reject);
  });
}

function runCommand(cmd, args) {
  return new Promise((resolve) => {
    const child = spawn(cmd, args, { cwd: ROOT });
    let stdout = '';
    let stderr = '';
    child.stdout.on('data', (d) => { stdout += d.toString(); });
    child.stderr.on('data', (d) => { stderr += d.toString(); });
    child.on('close', (code) => resolve({ code: code ?? 1, stdout, stderr }));
    child.on('error', (err) => resolve({ code: 1, stdout, stderr: err.message }));
  });
}

function countCsvRows(filePath) {
  if (!fs.existsSync(filePath)) return 0;
  const content = fs.readFileSync(filePath, 'utf-8');
  const lines = content.split(/\r?\n/).filter((l) => l.trim() !== '');
  return Math.max(0, lines.length - 1);
}

function countFilesRecursive(dirPath) {
  if (!fs.existsSync(dirPath)) return 0;
  let count = 0;
  for (const entry of fs.readdirSync(dirPath, { withFileTypes: true })) {
    const full = path.join(dirPath, entry.name);
    if (entry.isDirectory()) count += countFilesRecursive(full);
    else if (entry.isFile()) count += 1;
  }
  return count;
}

function parseCsvLine(line) {
  const cells = [];
  let cur = '';
  let inQuotes = false;
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i];
    if (ch === '"') {
      if (inQuotes && line[i + 1] === '"') {
        cur += '"';
        i += 1;
      } else {
        inQuotes = !inQuotes;
      }
    } else if (ch === ',' && !inQuotes) {
      cells.push(cur);
      cur = '';
    } else {
      cur += ch;
    }
  }
  cells.push(cur);
  return cells;
}

function readCsvDicts(relPath) {
  const full = path.join(ROOT, relPath);
  if (!fs.existsSync(full)) return [];
  const raw = fs.readFileSync(full, 'utf-8');
  const lines = raw.split(/\r?\n/).filter((l) => l.trim() !== '');
  if (lines.length <= 1) return [];
  const headers = parseCsvLine(lines[0]);
  const out = [];
  for (let i = 1; i < lines.length; i += 1) {
    const vals = parseCsvLine(lines[i]);
    if (vals.length !== headers.length) continue;
    const obj = {};
    headers.forEach((h, idx) => { obj[h] = vals[idx]; });
    out.push(obj);
  }
  return out;
}

function getWorkspaceStatus() {
  const manifest = MANIFEST_ITEMS.map((relPath) => {
    const full = path.join(ROOT, relPath);
    const exists = fs.existsSync(full);
    let details = '';
    if (exists) {
      const stat = fs.statSync(full);
      if (stat.isDirectory()) details = `${countFilesRecursive(full)} files`;
      else if (relPath.endsWith('.csv')) details = `${countCsvRows(full)} rows`;
      else details = `${Math.max(1, Math.round(stat.size / 1024))} KB`;
    }
    return { path: relPath, exists, details };
  });

  return {
    manifest,
    scoredRows: countCsvRows(path.join(ROOT, 'output.csv')),
    sampleRows: countCsvRows(path.join(ROOT, 'sample_predicted.csv')),
    mediaCount: countFilesRecursive(path.join(ROOT, 'dataset', 'media')),
    briefCount: countFilesRecursive(path.join(ROOT, 'dataset', 'campaign_briefs')),
    hasCodeZip: fs.existsSync(path.join(ROOT, 'code.zip')),
    hasChatZip: fs.existsSync(path.join(ROOT, 'chat_transcript.zip')),
  };
}

function getCases(source) {
  const isSample = source === 'sample';
  const outRows = readCsvDicts(isSample ? 'sample_predicted.csv' : 'output.csv');
  const reqRows = readCsvDicts(isSample ? 'dataset/sample_marketing_requests.csv' : 'dataset/marketing_requests.csv');
  const reqMap = Object.fromEntries(reqRows.map((r) => [r.case_id, r]));

  return outRows.map((r) => {
    const req = reqMap[r.case_id] || {};
    const safeParse = (s) => {
      try { return JSON.parse(s || '[]'); } catch { return []; }
    };
    return {
      case_id: r.case_id,
      campaign_id: req.campaign_id || '',
      objective: req.objective || '',
      budget_usd: req.budget_usd || '',
      as_of: req.as_of || '',
      decision_deadline: req.decision_deadline || '',
      question: req.question || '',
      allocations: safeParse(r.allocations_json),
      unallocated_budget_usd: r.unallocated_budget_usd,
      decision_metrics: safeParse(r.decision_metrics_json),
      creative_recommendations: safeParse(r.creative_recommendations_json),
      comparisons: safeParse(r.comparisons_json),
      evidence_refs: safeParse(r.evidence_refs_json),
      rationale: r.rationale || '',
    };
  });
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url || '/', `http://${req.headers.host || 'localhost'}`);
  const pathname = url.pathname;

  try {
    if (req.method === 'GET' && (pathname === '/api/health' || pathname === '/api/status')) {
      return sendJson(res, 200, { status: 'ok', ...getWorkspaceStatus() });
    }

    if (req.method === 'GET' && pathname === '/api/cases') {
      const source = url.searchParams.get('source') || 'output';
      return sendJson(res, 200, { cases: getCases(source) });
    }

    if (req.method === 'POST' && pathname === '/api/run') {
      const body = await readJsonBody(req);
      const args = ['code/main.py'];
      if (body.sample) args.push('--sample');
      const result = await runCommand('python3', args);
      return sendJson(res, result.code === 0 ? 200 : 400, {
        ok: result.code === 0,
        ...result,
        workspace: getWorkspaceStatus(),
      });
    }

    if (req.method === 'POST' && pathname === '/api/evaluate') {
      const body = await readJsonBody(req);
      const args = ['code/evaluation/evaluate.py', '--json'];
      if (body.sample) args.push('--sample');
      const result = await runCommand('python3', args);
      let report = null;
      try { report = JSON.parse(result.stdout); } catch { report = null; }
      return sendJson(res, 200, {
        ok: result.code === 0,
        report,
        stdout: result.stdout,
        stderr: result.stderr,
        workspace: getWorkspaceStatus(),
      });
    }

    if (req.method === 'POST' && pathname === '/api/package') {
      const result = await runCommand('python3', ['code/package_submission.py']);
      return sendJson(res, result.code === 0 ? 200 : 500, {
        ok: result.code === 0,
        ...result,
        workspace: getWorkspaceStatus(),
      });
    }

    if (req.method === 'POST' && pathname === '/api/tests') {
      const result = await runCommand('python3', ['-m', 'unittest', 'discover', '-s', 'code/tests', '-v']);
      return sendJson(res, 200, { ok: result.code === 0, ...result });
    }

    if (req.method === 'GET' && pathname.startsWith('/api/download/')) {
      const targetName = pathname.replace('/api/download/', '');
      const allowed = {
        'output.csv': 'output.csv',
        'sample_predicted.csv': 'sample_predicted.csv',
        'code.zip': 'code.zip',
        'chat_transcript.zip': 'chat_transcript.zip',
        'evaluation.md': 'code/evaluation/evaluation.md',
        'usage_report.md': 'code/evaluation/usage_report.md',
      };
      const rel = allowed[targetName];
      if (!rel) return sendJson(res, 404, { error: 'Not downloadable' });
      const filePath = path.join(ROOT, rel);
      if (!fs.existsSync(filePath)) return sendJson(res, 404, { error: `${targetName} not generated yet` });
      const contentType = targetName.endsWith('.zip') ? 'application/zip' : 'text/plain; charset=utf-8';
      res.writeHead(200, {
        'Content-Type': contentType,
        'Content-Disposition': `attachment; filename="${targetName}"`,
      });
      fs.createReadStream(filePath).pipe(res);
      return;
    }

    if (req.method === 'GET') {
      const filePath = path.join(PUBLIC_DIR, pathname === '/' ? 'index.html' : pathname.replace(/^\/+/, ''));
      if (filePath.startsWith(PUBLIC_DIR) && fs.existsSync(filePath) && fs.statSync(filePath).isFile()) {
        res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
        fs.createReadStream(filePath).pipe(res);
        return;
      }
    }

    sendJson(res, 404, { error: 'Not found' });
  } catch (err) {
    sendJson(res, 500, { error: err instanceof Error ? err.message : String(err) });
  }
});

server.listen(PORT, HOST, () => {
  console.log(`Campaign Agent Workbench listening on http://${HOST}:${PORT}`);
});
