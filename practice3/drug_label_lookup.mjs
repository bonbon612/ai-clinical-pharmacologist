import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { makeClient, normalize, passportAgents, searchAgents } from '../lib/agents.mjs';

const RXCUI = /^[0-9]{1,12}$/;
const SET_ID = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;
const FORMS = {
  tablet: /oral tablet/i,
  immediate_release_tablet: /^(?!.*(?:extended|delayed|modified|osmotic|disintegrating))(?=.*oral tablet)/i,
  extended_release_tablet: /extended release oral tablet/i,
  capsule: /oral capsule/i,
};
const MAX_ITEMS = 5;
const CHECK_BATCH_SIZE = 8;
const DAILYMED_SPLS = 'https://dailymed.nlm.nih.gov/dailymed/services/v2/spls.json';
const corpus = JSON.parse(readFileSync(new URL('./corpus/documents.json', import.meta.url), 'utf8'));
const get = makeClient();

async function lookupCorpusLabel(setId, rxcui) {
  const params = new URLSearchParams({ setid: setId, rxcui });
  const result = await get(`${DAILYMED_SPLS}?${params}`);
  return result.data.find(label => label.setid?.toLowerCase() === setId && label.title?.trim());
}

function confirmedLabels(records) {
  return [...new Map(records
    .filter(item => SET_ID.test(item?.setid) && typeof item.title === 'string' && item.title.trim())
    .map(item => [item.setid.toLowerCase(), { set_id: item.setid.toLowerCase(), title: item.title }]))
    .values()].slice(0, MAX_ITEMS);
}

async function lookupProductLabels(rxcui) {
  const params = new URLSearchParams({ rxcui, pagesize: '12' });
  const result = await get(`${DAILYMED_SPLS}?${params}`);
  return { labels: confirmedLabels(result.data), total: Number(result.metadata?.total_elements) || 0 };
}

async function findConfirmedProducts(products, lookup) {
  const verified = [];
  let failure;
  for (let i = 0; i < products.length && verified.length < MAX_ITEMS; i += CHECK_BATCH_SIZE) {
    const batch = await Promise.allSettled(products.slice(i, i + CHECK_BATCH_SIZE).map(async product => {
      const { labels, total } = await lookup(product.rxcui);
      return labels.length ? { drug: { rxcui: product.rxcui, name: product.name }, labels, total } : null;
    }));
    for (const result of batch) {
      if (result.status === 'rejected') failure ??= result.reason;
      else if (result.value) verified.push(result.value);
    }
  }
  // An unverified product is never offered, including when a source is offline.
  if (!verified.length && failure) throw failure;
  return verified;
}

async function preferredCorpusLabel(identifier, strengthMg, form, lookup) {
  for (const document of corpus) {
    const label = document.drug_label;
    if (!document.current || !label || (form && form !== 'tablet' && form !== label.form)) continue;
    const product = label.products.find(item =>
      (identifier === label.identifier || item.rxcui === identifier) &&
      (strengthMg === null || strengthMg === item.strength_mg));
    if (!product) continue;

    // Both product codes belong to the same instruction. With no strength
    // specified, the first is used solely to verify the DailyMed mapping.
    const setId = new URL(document.url).searchParams.get('setid');
    const verified = await lookup(setId, product.rxcui);
    if (!verified) continue;
    return {
      status: 'found',
      selection: 'corpus',
      drug: { rxcui: product.rxcui, name: label.name },
      total: 1,
      labels: [{ set_id: setId, title: verified.title }],
    };
  }
  return null;
}

function matchesProduct(product, name, strengthMg, form) {
  if (!['SCD', 'SBD'].includes(product.tty) || !RXCUI.test(String(product.rxcui))) return false;
  const title = product.name || '';
  // Compare exact words and quantities, avoiding related drugs and combinations.
  const alias = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  if ((name && !new RegExp(`\\b${alias}\\b`, 'i').test(title)) || /\s\/\s/.test(title)) return false;
  if (form && !FORMS[form].test(title)) return false;
  if (strengthMg !== null) {
    const quantities = Array.from(title.matchAll(/\b(\d+(?:\.\d+)?)\s+MG\b/gi), match => Number(match[1]));
    if (quantities.length !== 1 || quantities[0] !== strengthMg) return false;
  }
  return true;
}

export async function findDrugLabel(identifier, strengthMg = null, form = null,
  { search = searchAgents, passport = passportAgents, corpusLookup = lookupCorpusLabel,
    productLookup = lookupProductLabels } = {}) {
  const preferred = await preferredCorpusLabel(identifier, strengthMg, form, corpusLookup);
  if (preferred) return preferred;
  if (!RXCUI.test(identifier)) {
    const name = normalize(identifier).toLowerCase();
    const result = await search(name);
    // Approximate RxNorm suggestions are insufficient to link an official label.
    if (result.approximate) return { status: 'not_found' };
    const products = result.candidates.filter(item => matchesProduct(item, name, strengthMg, form));
    const ordered = [...products.filter(item => item.tty === 'SCD'), ...products.filter(item => item.tty === 'SBD')];
    const verified = await findConfirmedProducts(ordered, productLookup);
    if (!verified.length) return { status: 'not_found' };
    if (verified.length > 1) {
      return {
        status: 'clarify',
        total: Math.min(verified.length, MAX_ITEMS),
        options: verified.slice(0, MAX_ITEMS).map(item => item.drug),
      };
    }
    const [match] = verified;
    return { status: 'found', ...match, total: Math.max(match.labels.length, match.total) };
  }
  const rxcui = identifier;
  let record;
  try {
    record = await passport(rxcui);
  } catch (error) {
    if (error.message === 'Запись RxNorm не найдена') return { status: 'not_found' };
    throw error;
  }
  if (!['SCD', 'SBD'].includes(record.concept.tty)) return { status: 'specify_product' };
  if ((strengthMg !== null || form !== null)
    && !matchesProduct(record.concept, '', strengthMg, form)) return { status: 'not_found' };
  if (!record.labelsAvailable) throw new Error('DailyMed lookup failed');
  // passportAgents reads DailyMed's SPL list filtered by this exact RxCUI.
  const labels = confirmedLabels(record.labels);
  if (!labels.length) return { status: 'not_found' };
  return {
    status: 'found',
    drug: { rxcui, name: record.concept.name },
    total: Math.max(labels.length, Number(record.metadata?.total_elements) || 0),
    labels,
  };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    const { identifier, strength_mg, form } = JSON.parse(readFileSync(0, 'utf8'));
    process.stdout.write(JSON.stringify(await findDrugLabel(identifier, strength_mg, form)));
  } catch {
    // The parent process reports a generic source failure without echoing input.
    process.exitCode = 1;
  }
}
