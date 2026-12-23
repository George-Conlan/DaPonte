// vy_lapack.h: the linear algebra Da Ponte's numeric worker (compiler/src/numwork.dp) calls, as numpy calls it, so a
// result agrees with the Python evaluator's to the last digit. LAPACK and BLAS come from the OpenBLAS numpy ships
// (`daponte setup lapack` places it, under the names numpy's build gives its functions: 64-bit integers, a scipy_
// prefix). Each function takes and gives plain arrays, which Da Ponte's C calls understand (vy_ffi.hpp): matrices are
// n x n, row by row, and every array it gives is allocated here and released by free().
//
//   vy_inv(a, n)       numpy.linalg.inv: LAPACK dgesv against the identity
//   vy_matmul(a, b, n) the @ of two matrices: BLAS dgemm, row-major
//   vy_eig(a, n)       numpy.linalg.eig: LAPACK dgeev (right vectors only, workspace as LAPACK asks): the real and
//                      imaginary parts of the eigenvalues, and the vectors column by column as LAPACK gives them (a
//                      complex pair's two columns are its vector's real and imaginary parts)
//   vy_lstsq(a, b, m, n) numpy.linalg.lstsq for an m x n matrix and a vector: LAPACK dgelsd
//   vy_svd(a, m, n)    numpy.linalg.svd: LAPACK dgesdd, the singular values and the m x m matrix u
//   vy_pbsv(rows, cols, vals, b, n, kd)  a symmetric positive definite n x n matrix given by its entries (those
//                      on or below the diagonal, repeated ones summed: a finite-element matrix as it is assembled),
//                      within kd of the diagonal, solved against b: LAPACK dpbsv on the lower band
//   vy_sums(at, vals, n) n sums, vals[k] added to sum at[k] in the order given (numpy.add.at)
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <vector>

extern "C" {
void scipy_dgesv_64_(const int64_t* n, const int64_t* nrhs, double* a, const int64_t* lda, int64_t* ipiv, double* b,
                     const int64_t* ldb, int64_t* info);
void scipy_cblas_dgemm64_(int order, int transa, int transb, int64_t m, int64_t n, int64_t k, double alpha,
                          const double* a, int64_t lda, const double* b, int64_t ldb, double beta, double* c, int64_t ldc);
void scipy_dgeev_64_(const char* jobvl, const char* jobvr, const int64_t* n, double* a, const int64_t* lda, double* wr,
                     double* wi, double* vl, const int64_t* ldvl, double* vr, const int64_t* ldvr, double* work,
                     const int64_t* lwork, int64_t* info);
void scipy_dgelsd_64_(const int64_t* m, const int64_t* n, const int64_t* nrhs, double* a, const int64_t* lda, double* b,
                      const int64_t* ldb, double* s, const double* rcond, int64_t* rank, double* work,
                      const int64_t* lwork, int64_t* iwork, int64_t* info);
void scipy_dpbsv_64_(const char* uplo, const int64_t* n, const int64_t* kd, const int64_t* nrhs, double* ab,
                     const int64_t* ldab, double* b, const int64_t* ldb, int64_t* info);
void scipy_dgesdd_64_(const char* jobz, const int64_t* m, const int64_t* n, double* a, const int64_t* lda, double* s,
                      double* u, const int64_t* ldu, double* vt, const int64_t* ldvt, double* work, const int64_t* lwork,
                      int64_t* iwork, int64_t* info);
}

static inline double* vy_lapack_alloc(size_t n) { return (double*)std::malloc((n > 0 ? n : 1) * sizeof(double)); }

// OpenBLAS's x86-64 vector norm (dnrm2, inside dgeev's Householder steps) runs on the x87 unit, whose precision is
// the process's: on Windows a program built by MSVC, as Python is, starts it at 53 bits, one built by MinGW at 64.
// Set as Python has it, the same calls give the same bits.
static inline void vy_lapack_precision() {
#if defined(_WIN32) && defined(__GNUC__) && (defined(__x86_64__) || defined(__i386__))
    unsigned short cw = 0x027F;  // 53-bit precision, round to nearest, every exception masked (MSVC's start)
    __asm__ volatile("fldcw %0" : : "m"(cw));
#endif
}

// The inverse of the n x n matrix a; LAPACK's info (0, or the singular pivot).
static inline int64_t vy_inv(const double* a, size_t na, int64_t n, double** out, size_t* nout) {
    vy_lapack_precision();
    size_t m = (size_t)n;
    *nout = (na == m * m) ? m * m : 0;
    *out = vy_lapack_alloc(*nout);
    if (*nout == 0) return -1;
    std::vector<double> f(m * m), x(m * m, 0.0);  // column-major, as numpy hands them to LAPACK
    std::vector<int64_t> piv(m);
    for (size_t i = 0; i < m; ++i)
        for (size_t j = 0; j < m; ++j) f[j * m + i] = a[i * m + j];
    for (size_t i = 0; i < m; ++i) x[i * m + i] = 1.0;
    int64_t info = 0;
    scipy_dgesv_64_(&n, &n, f.data(), &n, piv.data(), x.data(), &n, &info);
    for (size_t i = 0; i < m; ++i)
        for (size_t j = 0; j < m; ++j) (*out)[i * m + j] = x[j * m + i];
    return info;
}

// a @ b for n x n matrices.
static inline int64_t vy_matmul(const double* a, size_t na, const double* b, size_t nb, int64_t n, double** out,
                                size_t* nout) {
    vy_lapack_precision();
    size_t m = (size_t)n;
    *nout = (na == m * m && nb == m * m) ? m * m : 0;
    *out = vy_lapack_alloc(*nout);
    if (*nout == 0) return -1;
    scipy_cblas_dgemm64_(101, 111, 111, n, n, n, 1.0, a, n, b, n, 0.0, *out, n);  // row-major, neither transposed
    return 0;
}

// The eigenvalues and right eigenvectors of the n x n matrix a; LAPACK's info.
static inline int64_t vy_eig(const double* a, size_t na, int64_t n, double** wr, size_t* nwr, double** wi, size_t* nwi,
                             double** vr, size_t* nvr) {
    vy_lapack_precision();
    size_t m = (size_t)n;
    bool fits = na == m * m && m > 0;
    *nwr = *nwi = fits ? m : 0;
    *nvr = fits ? m * m : 0;
    *wr = vy_lapack_alloc(*nwr);
    *wi = vy_lapack_alloc(*nwi);
    *vr = vy_lapack_alloc(*nvr);
    if (!fits) return -1;
    std::vector<double> f(m * m);
    for (size_t i = 0; i < m; ++i)
        for (size_t j = 0; j < m; ++j) f[j * m + i] = a[i * m + j];
    int64_t one = 1, query = -1, info = 0;
    double size = 0.0, vl = 0.0;
    scipy_dgeev_64_("N", "V", &n, f.data(), &n, *wr, *wi, &vl, &one, *vr, &n, &size, &query, &info);
    int64_t lwork = (int64_t)size;
    std::vector<double> work((size_t)(lwork > 0 ? lwork : 1));
    scipy_dgeev_64_("N", "V", &n, f.data(), &n, *wr, *wi, &vl, &one, *vr, &n, work.data(), &lwork, &info);
    return info;
}

// numpy.linalg.lstsq(a, b) for an m x n matrix a (row by row) and a vector b, rcond left to numpy (machine epsilon
// times the larger side): LAPACK dgelsd with the workspace it asks for, b in a buffer of max(m, n) rows as numpy
// lays it out. The n values of the solution; LAPACK's info.
static inline int64_t vy_lstsq(const double* a, size_t na, const double* b, size_t nb, int64_t m, int64_t n,
                               double** out, size_t* nout) {
    vy_lapack_precision();
    size_t rows = (size_t)m, cols = (size_t)n, ld = rows > cols ? rows : cols;
    bool fits = na == rows * cols && nb == rows && rows > 0 && cols > 0;
    *nout = fits ? cols : 0;
    *out = vy_lapack_alloc(*nout);
    if (!fits) return -1;
    std::vector<double> f(rows * cols), x(ld, 0.0), s(rows < cols ? rows : cols);
    for (size_t i = 0; i < rows; ++i)
        for (size_t j = 0; j < cols; ++j) f[j * rows + i] = a[i * cols + j];
    for (size_t i = 0; i < rows; ++i) x[i] = b[i];
    int64_t one = 1, lda = m, ldb = (int64_t)ld, rank = 0, query = -1, info = 0, isize = 0;
    double rcond = 2.220446049250313e-16 * (double)ld, size = 0.0;
    scipy_dgelsd_64_(&m, &n, &one, f.data(), &lda, x.data(), &ldb, s.data(), &rcond, &rank, &size, &query, &isize, &info);
    int64_t lwork = (int64_t)size;
    std::vector<double> work((size_t)(lwork > 0 ? lwork : 1));
    std::vector<int64_t> iwork((size_t)(isize > 0 ? isize : 1));
    scipy_dgelsd_64_(&m, &n, &one, f.data(), &lda, x.data(), &ldb, s.data(), &rcond, &rank, work.data(), &lwork,
                     iwork.data(), &info);
    for (size_t j = 0; j < cols; ++j) (*out)[j] = x[j];
    return info;
}

// numpy.linalg.svd(a) (full matrices) for an m x n matrix a, row by row: LAPACK dgesdd, every vector asked for. The
// singular values, largest first, and the m x m matrix u row by row; LAPACK's info.
static inline int64_t vy_svd(const double* a, size_t na, int64_t m, int64_t n, double** s, size_t* ns, double** u,
                             size_t* nu) {
    vy_lapack_precision();
    size_t rows = (size_t)m, cols = (size_t)n, k = rows < cols ? rows : cols;
    bool fits = na == rows * cols && rows > 0 && cols > 0;
    *ns = fits ? k : 0;
    *nu = fits ? rows * rows : 0;
    *s = vy_lapack_alloc(*ns);
    *u = vy_lapack_alloc(*nu);
    if (!fits) return -1;
    std::vector<double> f(rows * cols), uf(rows * rows), vt(cols * cols);
    for (size_t i = 0; i < rows; ++i)
        for (size_t j = 0; j < cols; ++j) f[j * rows + i] = a[i * cols + j];
    std::vector<int64_t> iwork(8 * k);
    int64_t query = -1, info = 0;
    double size = 0.0;
    scipy_dgesdd_64_("A", &m, &n, f.data(), &m, *s, uf.data(), &m, vt.data(), &n, &size, &query, iwork.data(), &info);
    int64_t lwork = (int64_t)size;
    std::vector<double> work((size_t)(lwork > 0 ? lwork : 1));
    scipy_dgesdd_64_("A", &m, &n, f.data(), &m, *s, uf.data(), &m, vt.data(), &n, work.data(), &lwork, iwork.data(), &info);
    for (size_t i = 0; i < rows; ++i)
        for (size_t j = 0; j < rows; ++j) (*u)[i * rows + j] = uf[j * rows + i];
    return info;
}

// The solution x of A x = b, A symmetric positive definite with its entries (row >= col; repeated ones summed in
// the order given) inside kd of the diagonal; LAPACK's info (0, or -100 for an entry outside the band or the matrix).
static inline int64_t vy_pbsv(const int64_t* rows, size_t nr, const int64_t* cols, size_t nc, const double* vals, size_t nv,
                              const double* b, size_t nb, int64_t n, int64_t kd, double** out, size_t* nout) {
    vy_lapack_precision();
    size_t m = (size_t)n, w = (size_t)kd + 1;
    *nout = (nb == m) ? m : 0;
    *out = vy_lapack_alloc(*nout);
    if (*nout == 0 || nr != nc || nr != nv) return -1;
    std::vector<double> ab(w * m, 0.0);  // column j holds A(j..j+kd, j): ab[(i - j) + j * (kd + 1)]
    for (size_t e = 0; e < nr; ++e) {
        int64_t i = rows[e], j = cols[e];
        if (i < j || i - j > kd || i >= n || j < 0) return -100;
        ab[(size_t)(i - j) + (size_t)j * w] += vals[e];
    }
    for (size_t i = 0; i < m; ++i) (*out)[i] = b[i];
    int64_t one = 1, ldab = (int64_t)w, info = 0;
    scipy_dpbsv_64_("L", &n, &kd, &one, ab.data(), &ldab, *out, &n, &info);
    return info;
}

// n sums, each vals[k] added to the sum at[k] in the order given, as numpy.add.at adds them; empty when an index is
// outside 0..n or the two lengths differ.
static inline int64_t vy_sums(const int64_t* at, size_t na, const double* vals, size_t nv, int64_t n, double** out,
                              size_t* nout) {
    bool fits = na == nv && n >= 0;
    for (size_t k = 0; fits && k < na; ++k) fits = at[k] >= 0 && at[k] < n;
    *nout = fits ? (size_t)n : 0;
    *out = vy_lapack_alloc(*nout);
    for (size_t k = 0; k < *nout; ++k) (*out)[k] = 0.0;
    for (size_t k = 0; fits && k < na; ++k) (*out)[at[k]] += vals[k];
    return fits ? 0 : -1;
}
