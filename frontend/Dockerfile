# Fichier: frontend/Dockerfile

# --- ÉTAPE 1 : BUILD ---
FROM mirror.gcr.io/library/node:22-alpine AS builder
WORKDIR /app
COPY package*.json ./
RUN npm install
COPY . .

# URL HTTPS du backend (Cloud Run, etc.) — obligatoire au build : --build-arg ou deploy.yml (vars.VITE_API_URL)
ARG VITE_API_URL
ARG VITE_APP_BUILD_ID
# Étiquette du déploiement (paie-AAAA-MM-JJ.N), affichée en bas du menu.
ARG VITE_APP_VERSION=""
# "prod" (défaut) ou "test". Figé au build : l'indicateur d'environnement
# de test est éliminé du bundle de production, pas masqué à l'exécution.
ARG VITE_APP_ENV=prod
# "off" coupe le mode paie (menu réduit) pour tout le site ; vide : actif.
ARG VITE_PAYROLL_FOCUS=""
ENV VITE_API_URL=${VITE_API_URL}
ENV VITE_APP_BUILD_ID=${VITE_APP_BUILD_ID}
ENV VITE_APP_VERSION=${VITE_APP_VERSION}
ENV VITE_APP_ENV=${VITE_APP_ENV}
ENV VITE_PAYROLL_FOCUS=${VITE_PAYROLL_FOCUS}
RUN npm run build

# --- ÉTAPE 2 : PRODUCTION ---
FROM mirror.gcr.io/library/nginx:alpine
COPY --from=builder /app/dist /usr/share/nginx/html
COPY nginx.template.conf /etc/nginx/nginx.template.conf

# Variables d'environnement par défaut
ENV PORT=80

CMD sh -c "envsubst '\$PORT' < /etc/nginx/nginx.template.conf > /etc/nginx/conf.d/default.conf && nginx -g 'daemon off;'"
