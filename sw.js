/* 실시간 지하철 PWA Service Worker — GitHub Pages 화면 미리보기용
 * - 프로젝트 페이지(/subway-live/) 하위 경로에서 동작하도록 상대 경로 사용
 * - 정적 미리보기에는 백엔드(/api)가 없으므로 API 처리 없음
 * - 화면 이동(navigation)은 네트워크 우선, 오프라인일 때 캐시된 셸로 폴백
 * 배포 후 셸을 갱신하려면 CACHE_NAME의 버전을 올리세요.
 */
const CACHE_NAME = "subway-live-ghpages-v1";
const SHELL_ASSETS = ["./", "./index.html", "./manifest.json", "./icon.svg"];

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
  if (!url.pathname.startsWith(new URL("./", self.location.href).pathname)) return;

  // 1) 화면 이동은 네트워크 우선(새 배포를 바로 반영), 오프라인이면 캐시된 셸
  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req)
        .then((res) => {
          const copy = res.clone();
          caches
            .open(CACHE_NAME)
            .then((cache) => cache.put("./index.html", copy))
            .catch(() => {});
          return res;
        })
        .catch(() => caches.match("./index.html"))
    );
    return;
  }

  // 2) 그 밖의 정적 셸 자원은 캐시 우선, 없으면 네트워크에서 받아 캐시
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
