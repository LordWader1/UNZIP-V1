# Advanced Telegram ZIP Extractor & Media Uploader Bot

A highly efficient Telegram bot that downloads ZIP archives, recursively extracts them in a secure sandbox, detects media files (Video, Audio, Images, Documents), and automatically uploads them back to the user.

## Features
- **High File Limits:** Built with Pyrogram, supporting Telegram's 2GB file limitations.
- **Progress Tracking:** Real-time upload and download progress bars.
- **Security & Terms of Use:** Path traversal protection, automatic temp file cleanup, and mandatory first-time `/terms` agreement making uploaders solely responsible for all content they send or process.
- **Membership Tier:** Normal/Free users get unlimited extractions (with 12-hour shortener verification when enabled) and full split-archive support; Premium users get ad-free, unlimited access without shortener verification (30, 60+ days).
- **Split ZIP Support:** Extract both standard `.zip` files and split archives (`.zip.001`, `.zip.002`, ..., or `.z01` + `.zip`).
- **Admin Panel (`/admin`):**
  - **Bot Stats & Premium Management:** View user/ZIP stats, add/remove premium users, and customize default premium duration.
  - **Free User Limits:** Dynamically manage free daily ZIP limits (presets, custom, disable, unlimited), max file size (MB), and reset today's free quotas.
  - **Force Subscribe:** Enable/disable channel subscription requirement, set channel (`@username`, ID, or forwarded post), and configure custom invite links.
  - **Auto-Delete Files:** Independently toggle & manage timers for deleting user-sent input ZIPs (default 5 min) and bot-uploaded extracted result files (default 12 hours), persisted across restarts.
  - **Time Limits Management:** Configure auto-delete delay, free user cooldown time between ZIPs, token access duration, and default premium duration.
  - **Shortener & Token Verification:** Require free users to verify via your URL shortener website to unlock bot access (default 12 hours), with API testing, custom duration, and tutorial link support.
  - **Anti-Bypass & Ban System:** Rejects abnormally fast shortener verifications, warns & regenerates a fresh link silently, auto-bans after repeated attempts (default 5), alerts admins, and supports `/ban` / `/unban`.
  - **Broadcast:** Interactive broadcast (supports text and media) or `/broadcast` command.

## Deployment on Heroku

1. **Fork/Clone** this repository to your GitHub account.
2. Go to [Heroku](https://dashboard.heroku.com/), create a new app.
3. In the **Deploy** tab, connect your GitHub repository.
4. Go to **Settings > Reveal Config Vars** and add the variables below.
5. In the **Resources** tab, turn off `web` and turn on `worker`.
6. Click **Deploy Branch** in the Deploy tab.

### Required & Optional Environment Variables
| Variable | Description |
|---|---|
| `API_ID` | Telegram API ID (get from my.telegram.org) |
| `API_HASH` | Telegram API Hash (get from my.telegram.org) |
| `BOT_TOKEN` | Bot Token from @BotFather |
| `MONGO_URI` | MongoDB Connection String (from MongoDB Atlas) |
| `DATABASE_NAME` | Name of your MongoDB Database (default: zipextractor) |
| `ADMIN_IDS` | Comma-separated list of Admin Telegram IDs (e.g. 12345,67890) |
| `OWNER_USERNAME` | Owner Telegram username (Default: @Im_MrDoom) |
| `CHANNEL_USERNAME` | Official Updates Channel username (Default: @Doom_bots) |
| `MAX_FILE_SIZE_MB` | Default max ZIP size in MB (Default: 2000) |
| `FREE_DAILY_LIMIT` | Default ZIP limit for free users (`-1` = unlimited, `0` = disabled, Default: -1) |
| `FREE_COOLDOWN_SECONDS` | Default cooldown in seconds for free users (Default: 0) |
| `PREMIUM_DAILY_LIMIT` | ZIP limit for premium. Set to `0` for unlimited (Default: 0) |
| `PREMIUM_DEFAULT_DAYS` | Default days for `/addpremium` (Default: 30) |
| `TIMEZONE` | Timezone for midnight quota resets (Default: Asia/Kolkata) |
| `FORCE_SUB_ENABLED` | Initial Force Subscribe toggle (`true`/`false`, Default: false) |
| `FORCE_SUB_CHANNEL` | Initial Force Subscribe channel `@username` or `-100...` ID |
| `FORCE_SUB_INVITE_LINK` | Optional custom invite link for private channels |
| `AUTO_DELETE_ENABLED` | Initial Result Files Auto-Delete toggle (`true`/`false`, Default: true) |
| `AUTO_DELETE_TIME` | Initial Result Files Auto-Delete delay in seconds (Default: 43200 = 12 hours) |
| `USER_AUTO_DELETE_ENABLED` | Initial User Input ZIP Auto-Delete toggle (`true`/`false`, Default: true) |
| `USER_AUTO_DELETE_TIME` | Initial User Input ZIP Auto-Delete delay in seconds (Default: 300 = 5 minutes) |
| `SHORTENER_ENABLED` | Initial Shortener verification toggle (`true`/`false`, Default: false) |
| `SHORTENER_URL` | Your shortener website domain or API URL (e.g. `shrinkme.io`) |
| `SHORTENER_API` | API key from your shortener account |
| `VERIFY_DURATION_SECONDS` | Access token validity in seconds (Default: 43200 = 12 hours) |
| `VERIFY_TUTORIAL_URL` | Optional "How to Verify" tutorial link shown to users |
| `ANTI_BYPASS_ENABLED` | Enable minimum-time anti-bypass protection (`true`/`false`, Default: true) |
| `MIN_VERIFY_SECONDS` | Minimum seconds required to complete shortlink verification (Default: 25) |
| `MAX_BYPASS_STRIKES` | Bypass attempts before automatic permanent ban (Default: 5) |

### Setup Database
1. Go to [MongoDB Atlas](https://www.mongodb.com/cloud/atlas).
2. Create a Free Cluster.
3. Go to Database Access, create a user and password.
4. Go to Network Access, allow access from anywhere (`0.0.0.0/0`).
5. Copy the connection string into the `MONGO_URI` Heroku variable.
