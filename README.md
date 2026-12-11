# Clan Info API (Vercel)

`GET /clan?clan_id=3101807266&region=BD`
Optional: `&members=0` (members list skip), `&key=API_KEY`

## Deploy
1. `npm i -g vercel` then `vercel` (ya GitHub repo import karke Vercel dashboard se deploy)
2. Project Settings -> Environment Variables:
   - `JWT_URL`   = (recommended) URL jo fresh JWT return kare (JSON `token`/`jwt`/`jwt_token` ya plain text); API khud cache + refresh karegi
   - `JWT_URL_KEY` = (optional) JWT_URL ke liye X-API-Key
   - `CLAN_JWT`  = static JWT (JWT_URL na ho to; expire hota hai)
   - `API_KEY`   = koi bhi secret (optional, API protect karne ke liye)
   - `SERVER_URL`= (optional) game server override
3. Redeploy.

Sirf `CLAN_JWT` use karne par token expire hone pe `JWT expired` error aayegi.
`JWT_URL` set ho to 401/403 par API naya token le kar ek baar retry karti hai.
