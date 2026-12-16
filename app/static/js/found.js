// "Species you've found": the species Kenali has confirmed for this person. Without an account the list is kept in this
// browser (localStorage) and nothing is sent anywhere. Signed in, the count comes from the account (GET /api/me/species).
const KEY = "kenali_found_species";

function read() {
  try {
    const data = JSON.parse(localStorage.getItem(KEY) || "{}");
    return data && typeof data === "object" && !Array.isArray(data) ? data : {};
  } catch (e) {
    return {};
  }
}

// The old "Remember my location choice" setting was removed. Its flag is dropped so that nothing is left behind.
export function dropRetiredFlags() {
  try { localStorage.removeItem("kenali_remember_location"); } catch (e) { /* storage is switched off */ }
}

// Called after a confirmed result. Never throws: the count is a convenience.
export function rememberFound(scientificName, commonName) {
  try {
    const data = read();
    const old = data[scientificName] || { count: 0 };
    data[scientificName] = { common_name: commonName || old.common_name || null, count: old.count + 1 };
    localStorage.setItem(KEY, JSON.stringify(data));
  } catch (e) { /* storage is full or switched off */ }
}

// [{scientific_name, common_name, count}], most often first
export function foundHere() {
  const data = read();
  return Object.entries(data)
    .map(([scientific_name, v]) => ({ scientific_name, common_name: v && v.common_name ? String(v.common_name) : null, count: Number(v && v.count) || 1 }))
    .sort((a, b) => b.count - a.count || a.scientific_name.localeCompare(b.scientific_name));
}

export function forgetFound() {
  try { localStorage.removeItem(KEY); } catch (e) { /* nothing to clear */ }
}
