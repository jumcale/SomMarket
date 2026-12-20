import axios from "axios";
import { API_BASE } from "./config";
import { ApiError, errorMessage } from "./errors";

const CART_KEY = "somtech.cartToken";

const http = axios.create({ baseURL: API_BASE, withCredentials: true, timeout: 20000 });

http.interceptors.request.use((config) => {
  const token = localStorage.getItem(CART_KEY);
  if (token) config.headers["X-Cart-Token"] = token;
  return config;
});

http.interceptors.response.use(
  (response) => {
    const token = response.headers["x-cart-token"];
    if (token) localStorage.setItem(CART_KEY, token);
    return response;
  },
  (error) => Promise.reject(new ApiError(errorMessage(error), error?.response?.status)),
);

export const liveApi = {
  get: (path, params) => http.get(path, { params }).then((r) => r.data),
  post: (path, body) => http.post(path, body).then((r) => r.data),
  patch: (path, body) => http.patch(path, body).then((r) => r.data),
  delete: (path) => http.delete(path).then((r) => r.data),
};
