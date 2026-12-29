// The page is built twice: for `personal-finance-agent serve`, and as the online
// version (`vite build --mode online`), which people may open on a phone.
export const ONLINE = import.meta.env.MODE === "online";
export const DEVICE = ONLINE ? "device" : "computer";
