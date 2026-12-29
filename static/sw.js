/* 실시간 지하철 PWA Service Worker
 * - 앱 셸(/, /manifest.json, /icon.svg)은 설치 시 미리 캐시
 * - /api/ 요청은 항상 네트워크 우선, 실패 시 마지막 캐시(없으면 안내 JSON)
 * - 화면 이동(navigation)은 네트워크 우선, 오프라인일 때 캐시된 셸로 폴백
 * 배포 후 셸을 갱신하려면 CACHE_NAME의 버전을 올리세요.
 */
const CACHE_NAME = "subway-live-shell-v1";
const SHELL_ASSETS = ["/", "/manifest.json", "/icon.svg"];
const OFFLINE_API_BODY = JSON.stringify({
  ok: false,
  error: "오프라인 상태입니다. 네트워크에 연결된 뒤 다시 시도해 주세요.",
  lines: [],
  by_line: {},
  maps: {},
  maps_branch: {},
});

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE_NAME)
      .then((cache) => cache.addAll(SHELL_ASSETS))
      .catch(() => {})
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((key) => key !== CACHE_NAME).map((key) => caches.delete(key)))
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // 1) 실시간 API는 항상 네트워크 우선
  if (url.pathname.startsWith("/api/")) {
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res && res.ok) {
            const copy = res.clone();
            caches
              .open(CACHE_NAME)
              .then((cache) => cache.put(req, copy))
              .catch(() => {});
          }
          return res;
        })
        .catch(async () => {
          const cached = await caches.match(req);
          if (cached) return cached;
          return new Response(OFFLINE_API_BODY, {
            status: 503,
            headers: { "Content-Type": "application/json; charset=utf-8" },
          });
        })
    );
    return;
  }

  // 2) 화면 이동은 네트워크 우선(새 배포를 바로 반영), 오프라인이면 캐시된 셸
  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req)
        .then((res) => {
          const copy = res.clone();
          caches
            .open(CACHE_NAME)
            .then((cache) => cache.put("/", copy))
            .catch(() => {});
          return res;
        })
        .catch(() => caches.match("/"))
    );
    return;
  }

  // 3) 그 밖의 정적 셸 자원은 캐시 우선, 없으면 네트워크에서 받아 캐시
  event.respondWith(
    caches.match(req).then(
      (cached) =>
        cached ||
        fetch(req).then((res) => {
          if (res && res.ok) {
            const copy = res.clone();
            caches
              .open(CACHE_NAME)
              .then((cache) => cache.put(req, copy))
              .catch(() => {});
          }
          return res;
        })
    )
  );
});
