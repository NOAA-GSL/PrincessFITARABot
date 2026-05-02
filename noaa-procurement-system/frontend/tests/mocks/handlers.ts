import { http, HttpResponse } from 'msw';

const API = 'http://localhost/api';

export const handlers = [
  http.get(`${API}/intake`, () =>
    HttpResponse.json({ intakes: [], total: 0, page: 1, per_page: 20 })
  ),
  http.get(`${API}/packages`, () =>
    HttpResponse.json({ packages: [], total: 0, page: 1, per_page: 20 })
  ),
];
