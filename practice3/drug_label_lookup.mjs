import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { normalize, passportAgents, searchAgents } from '../lib/agents.mjs';

const RXCUI = /^[0-9]{1,12}$/;
const SET_ID = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;
const FORMS = {
  tablet: /oral tablet/i,
  immediate_release_tablet: /^(?!.*(?:extended|delayed|modified|osmotic|disintegrating))(?=.*oral tablet)/i,
  extended_release_tablet: /extended release oral tablet/i,
  capsule: /oral capsule/i,
};
const MAX_ITEMS = 5;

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
  { search = searchAgents, passport = passportAgents } = {}) {
  let rxcui = identifier;
  if (!RXCUI.test(identifier)) {
    const name = normalize(identifier).toLowerCase();
    const result = await search(name);
    // Approximate RxNorm suggestions are insufficient to link an official label.
    if (result.approximate) return { status: 'not_found' };
    const products = result.candidates.filter(item => matchesProduct(item, name, strengthMg, form));
    const generic = products.filter(item => item.tty === 'SCD');
    const exact = generic.length ? generic : products;
    if (!exact.length) return { status: 'not_found' };
    if (exact.length > 1) {
      return {
        status: 'clarify',
        total: exact.length,
        options: exact.slice(0, MAX_ITEMS).map(item => ({ rxcui: item.rxcui, name: item.name })),
      };
    }
    rxcui = exact[0].rxcui;
  }
  let record;
  try {
    record = await passport(rxcui);
  } catch (error) {
    if (error.message === 'Запись RxNorm не найдена') return { status: 'not_found' };
    throw error;
  }
  if (!['SCD', 'SBD'].includes(record.concept.tty)) return { status: 'specify_product' };
  if (RXCUI.test(identifier) && (strengthMg !== null || form !== null)
    && !matchesProduct(record.concept, '', strengthMg, form)) return { status: 'not_found' };
  if (!record.labelsAvailable) throw new Error('DailyMed lookup failed');
  // passportAgents reads DailyMed's SPL list filtered by this exact RxCUI.
  const labels = [...new Map(record.labels
    .filter(item => SET_ID.test(item.setid))
    .map(item => [item.setid.toLowerCase(), { set_id: item.setid.toLowerCase(), title: item.title }]))
    .values()].slice(0, MAX_ITEMS);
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
