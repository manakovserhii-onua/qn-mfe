/* Fast discrete-event simulation of the closed fork-join network (same semantics as sim.py):
   N users, exponential think time Z, FCFS multi-server stations with exponential service,
   constant client delay per HTTP request (rtt/2 before and after the chain of visits),
   page = sequential requests, then B parallel branches, page ends when all branches end.
   Besides R and X it records the branch times (from the fork to the branch end), the fork time
   (their maximum), batch-means confidence intervals and the empirical marginal distributions of
   the branch times, so that E[max] under independence (product of the empirical marginals) can
   be compared with the actual E[max] - this isolates the effect of the dependence between branches.
   Build: gcc -O3 -march=native -o fjsim fjsim.c -lm      Input: model file on stdin (see fjsim.py).
   N2b: 'fjsim gen' reads after the line of server counts one more line: family (0 - the two-moment
   fit of qnmodel.ph_fit: constant / shifted Erlang / mixed Erlang / exponential / balanced H2;
   1 - lognormal; 2 - gamma) and the squared coefficients of variation cs2 of the K stations. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdint.h>

#define MAXK 16
#define MAXSEG 9
#define MAXST 64
#define HB 0.05            /* histogram bin, ms */
#define HN 2000000         /* up to 100 s */

static uint64_t s4[4];
static inline uint64_t rotl(uint64_t x, int k) { return (x << k) | (x >> (64 - k)); }
static uint64_t nxt(void) { uint64_t r = rotl(s4[1] * 5, 7) * 9, t = s4[1] << 17;
  s4[2] ^= s4[0]; s4[3] ^= s4[1]; s4[1] ^= s4[2]; s4[0] ^= s4[3]; s4[2] ^= t; s4[3] = rotl(s4[3], 45); return r; }
static inline double unif(void) { return ((nxt() >> 11) + 0.5) * (1.0 / 9007199254740992.0); }
static inline double expo(double m) { return -m * log(unif()); }
static int GEN = 0, FAM = 0; static double CS2[MAXK];
#define KMAXF 20
static double gauss(void) { return sqrt(-2.0 * log(unif())) * cos(6.283185307179586 * unif()); }
static double gam(double a) {                     /* Marsaglia-Tsang, mean a */
  if (a < 1) return gam(a + 1) * pow(unif(), 1.0 / a);
  double d = a - 1.0 / 3, c = 1 / sqrt(9 * d);
  for (;;) { double x = gauss(), v = 1 + c * x; if (v <= 0) continue; v = v * v * v; double u = unif();
    if (log(u) < 0.5 * x * x + d - d * v + d * log(v)) return d * v; } }
static double erl(int k, double mu) { double s = 0; for (int i = 0; i < k; i++) s -= log(unif()); return s / mu; }
static double svc(int k, double m) {              /* service time of station k with mean m */
  if (!GEN) return expo(m);
  double c2 = CS2[k];
  if (c2 <= 1e-12) return m;
  if (fabs(c2 - 1) < 1e-12) return expo(m);
  if (FAM == 1) { double s2 = log(1 + c2); return exp(log(m) - s2 / 2 + sqrt(s2) * gauss()); }
  if (FAM == 2) return m * c2 * gam(1 / c2);
  if (c2 > 1) { double p1 = 0.5 * (1 + sqrt((c2 - 1) / (c2 + 1)));
    return unif() < p1 ? expo(m / (2 * p1)) : expo(m / (2 * (1 - p1))); }
  if (c2 < 1.0 / KMAXF) { double dl = m * (1 - sqrt(KMAXF * c2)); return dl + erl(KMAXF, KMAXF / (m - dl)); }
  int kk = (int)ceil(1 / c2 - 1e-12); double p = (kk * c2 - sqrt(kk * (1 + c2) - kk * kk * c2)) / (1 + c2), mu = (kk - p) / m;
  return erl(unif() < p ? kk - 1 : kk, mu); }

typedef struct { int type, st; double v; } Step;           /* type 0: delay v; 1: visit st, mean v */
static int K, N, NSEG, nst[MAXSEG], cap[MAXK];
static Step seg[MAXSEG][MAXST];
static double Z, T, WARM;

/* tasks: per user one task per segment (0 = sequential part, 1..B = branches) */
typedef struct { int user, sg, step; } Task;
static Task *task;
/* event heap */
typedef struct { double t; long seq; int task; } Ev;
static long evseq = 0;   /* ties broken in scheduling order (FIFO), as in SimPy */
static Ev *heap; static int hn;
static inline int before(double t1, long s1, double t2, long s2) { return t1 < t2 || (t1 == t2 && s1 < s2); }
static void push(double t, int id) { long sq = evseq++; int i = hn++; while (i) { int p = (i - 1) / 2; if (!before(t, sq, heap[p].t, heap[p].seq)) break; heap[i] = heap[p]; i = p; } heap[i].t = t; heap[i].seq = sq; heap[i].task = id; }
static Ev pop(void) { Ev top = heap[0], x = heap[--hn]; int i = 0; for (;;) { int c = 2 * i + 1; if (c >= hn) break;
    if (c + 1 < hn && before(heap[c + 1].t, heap[c + 1].seq, heap[c].t, heap[c].seq)) c++; if (!before(heap[c].t, heap[c].seq, x.t, x.seq)) break; heap[i] = heap[c]; i = c; } heap[i] = x; return top; }
/* FCFS queues */
static int *qbuf[MAXK], qh[MAXK], qt[MAXK], qn[MAXK], busy[MAXK], qcap;
static double busyt[MAXK];
/* per-user state */
static double *t0, *tfork; static int *left; static double *bt;   /* bt[user*B + b] */
static int *inserv;   /* task currently in service: 1 if the pending event is a service end */

int main(int argc, char **argv) {
  int nbatch, order = 0; unsigned long long seed;
  if (scanf("%d %d %lf %lf %lf %llu %d %d", &K, &N, &Z, &T, &WARM, &seed, &nbatch, &order) != 8) return 1;
  /* order 0: branches are started in their fixed order (simultaneous requests reach a station in that order);
     order 1: random order of the simultaneous branch starts (equally likely permutations) */
  for (int k = 0; k < K; k++) scanf("%d", &cap[k]);
  if (argc > 1 && !strcmp(argv[1], "gen")) { GEN = 1; scanf("%d", &FAM); for (int k = 0; k < K; k++) scanf("%lf", &CS2[k]); }
  scanf("%d", &NSEG);
  for (int g = 0; g < NSEG; g++) { scanf("%d", &nst[g]); for (int i = 0; i < nst[g]; i++) scanf("%d %d %lf", &seg[g][i].type, &seg[g][i].st, &seg[g][i].v); }
  int B = NSEG - 1;
  s4[0] = seed * 0x9E3779B97F4A7C15ULL + 1; s4[1] = seed ^ 0xD1B54A32D192ED03ULL; s4[2] = 0x8CB92BA72F3D8DD7ULL + seed; s4[3] = 0x6A09E667F3BCC909ULL;
  for (int i = 0; i < 20; i++) nxt();
  int NT = N * NSEG;
  task = calloc(NT, sizeof(Task)); heap = malloc(sizeof(Ev) * (NT + 16)); inserv = calloc(NT, sizeof(int));
  qcap = NT + 1; for (int k = 0; k < K; k++) qbuf[k] = malloc(sizeof(int) * qcap);
  t0 = calloc(N, sizeof(double)); tfork = calloc(N, sizeof(double)); left = calloc(N, sizeof(int)); bt = calloc((size_t)N * (B ? B : 1), sizeof(double));
  for (int u = 0; u < N; u++) for (int g = 0; g < NSEG; g++) { task[u * NSEG + g].user = u; task[u * NSEG + g].sg = g; task[u * NSEG + g].step = -1; }
  /* statistics */
  double bl = T / nbatch; double *bR = calloc(nbatch, sizeof(double)), *bC = calloc(nbatch, sizeof(double)), *bF = calloc(nbatch, sizeof(double));
  double sumB[MAXSEG] = {0}, sumBB[MAXSEG][MAXSEG] = {{0}}, sumF = 0, sumSeq = 0; long cnt = 0;
  float *hist = B ? calloc((size_t)B * HN, sizeof(float)) : NULL;
  /* user start: think-time stagger (uniform(0, Z) then exponential think) - task id with step -1 = think */
  for (int u = 0; u < N; u++) push(unif() * Z + expo(Z), u * NSEG);   /* seq task starts the page */
  double now = 0, end = WARM + T;
  while (hn) {
    Ev e = pop(); now = e.t; if (now > end) break;
    int id = e.task; Task *tk = &task[id]; int u = tk->user;
    if (inserv[id]) {          /* service end at station of current step */
      int k = seg[tk->sg][tk->step].st; inserv[id] = 0; busy[k]--;
      if (qn[k]) { int j = qbuf[k][qh[k]]; qh[k] = (qh[k] + 1) % qcap; qn[k]--; busy[k]++;
        Task *tj = &task[j]; double s = svc(k, seg[tj->sg][tj->step].v); if (now >= WARM) busyt[k] += s; inserv[j] = 1; push(now + s, j); }
    }
    if (tk->sg == 0 && tk->step == -1) t0[u] = now;     /* page starts */
    /* advance to next step */
    tk->step++;
    if (tk->step < nst[tk->sg]) {
      Step *st = &seg[tk->sg][tk->step];
      if (st->type == 0) push(now + st->v, id);
      else { int k = st->st;
        if (busy[k] < cap[k]) { busy[k]++; double s = svc(k, st->v); if (now >= WARM) busyt[k] += s; inserv[id] = 1; push(now + s, id); }
        else { qbuf[k][qt[k]] = id; qt[k] = (qt[k] + 1) % qcap; qn[k]++; } }
      continue;
    }
    /* segment finished */
    tk->step = -1;
    if (tk->sg == 0) {
      if (B == 0) goto page_done;
      tfork[u] = now; left[u] = B;
      int perm[MAXSEG]; for (int b = 0; b < B; b++) perm[b] = b + 1;
      if (order) for (int b = B - 1; b > 0; b--) { int j = (int)(unif() * (b + 1)); int t = perm[b]; perm[b] = perm[j]; perm[j] = t; }
      for (int b = 0; b < B; b++) { push(now, u * NSEG + perm[b]); task[u * NSEG + perm[b]].step = -1; }
      /* the pushed events advance step -1 -> 0 immediately */
      continue;
    }
    bt[(size_t)u * B + tk->sg - 1] = now - tfork[u];
    if (--left[u]) continue;
  page_done:
    if (t0[u] >= WARM) {
      double R = now - t0[u]; int bi = (int)((t0[u] - WARM) / bl); if (bi >= nbatch) bi = nbatch - 1;
      bR[bi] += R; bC[bi] += 1; cnt++;
      if (B) { double F = now - tfork[u]; bF[bi] += F; sumF += F; sumSeq += tfork[u] - t0[u];
        for (int a = 0; a < B; a++) { double x = bt[(size_t)u * B + a]; sumB[a] += x; for (int c = 0; c < B; c++) sumBB[a][c] += x * bt[(size_t)u * B + c];
          long h = (long)(x / HB); if (h >= HN) h = HN - 1; hist[(size_t)a * HN + h] += 1.0f; } }
    }
    push(now + expo(Z), u * NSEG);   /* think, then next page (seq task step -1) */
  }
  /* output */
  double Rm = 0, C = 0; for (int i = 0; i < nbatch; i++) { Rm += bR[i]; C += bC[i]; } Rm /= C;
  double v = 0; for (int i = 0; i < nbatch; i++) { double r = bR[i] / bC[i] - Rm; v += r * r; } v /= (nbatch - 1);
  double Fm = sumF / cnt, vF = 0; for (int i = 0; i < nbatch; i++) { double r = bF[i] / bC[i] - Fm; vF += r * r; } vF /= (nbatch - 1);
  printf("{\"N\":%d,\"X\":%.6f,\"R\":%.6f,\"R_se\":%.6f,\"pages\":%ld", N, C / T * 1000, Rm, sqrt(v / nbatch), cnt);
  printf(",\"U\":["); for (int k = 0; k < K; k++) printf("%s%.6f", k ? "," : "", busyt[k] / (cap[k] * T)); printf("]");
  if (B) {
    printf(",\"seq\":%.6f,\"Efork\":%.6f,\"Efork_se\":%.6f,\"Eb\":[", sumSeq / cnt, Fm, sqrt(vF / nbatch));
    for (int a = 0; a < B; a++) printf("%s%.6f", a ? "," : "", sumB[a] / cnt);
    printf("],\"corr\":[");
    for (int a = 0; a < B; a++) for (int c = 0; c < B; c++) { double ma = sumB[a] / cnt, mc = sumB[c] / cnt;
      double cov = sumBB[a][c] / cnt - ma * mc, va = sumBB[a][a] / cnt - ma * ma, vc = sumBB[c][c] / cnt - mc * mc;
      printf("%s%.5f", (a || c) ? "," : "", cov / sqrt(va * vc)); }
    /* E[max] of independent branches with the empirical marginals: int (1 - prod F_b) */
    double Ei = 0; double *F = calloc(B, sizeof(double));
    for (long h = 0; h < HN; h++) { double p = 1; for (int a = 0; a < B; a++) { F[a] += hist[(size_t)a * HN + h] / cnt; p *= F[a]; } Ei += (1 - p) * HB; }
    /* bin midpoint correction: F is evaluated at the right edges of the bins, so the sum is too small by HB/2 */
    printf("],\"Efork_indep\":%.6f", Ei + HB / 2);
  }
  printf("}\n");
  return 0;
}
