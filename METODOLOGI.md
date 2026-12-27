# Metodologi: apakah harga searah dengan kinerja?

Created by Vito Muhammad

Dokumen ini menjelaskan dasar dan langkah hitungan divergensi di aplikasi Nilai Wajar. Semua angka per saham ada di
halaman sahamnya (bagian **Harga lawan kinerja**) dan bisa diunduh sebagai CSV, jadi siapa pun bisa menghitung ulang.

## Dasarnya

Harga saham selalu sama dengan kinerja per saham dikali rasio valuasinya:

    Harga = Laba per saham × P/E

Hal yang sama berlaku untuk pendapatan (P/S). Artinya, kalau pasar tetap menilai perusahaan dengan rasio yang sama, harga
harus tumbuh secepat kinerja per sahamnya. Kalau tidak, rasionya yang berubah. Rasio bisa berubah karena dua hal:

1. **Seluruh pasar** kini membayar lebih murah atau lebih mahal (suku bunga, arus dana asing, sentimen).
2. **Saham itu sendiri** dinilai berbeda. Bagian inilah yang disebut divergensi.

Rumusnya memisahkan nomor 1 dari nomor 2, lalu memeriksa apakah sisanya lebih besar dari gerak biasa.

## Rumusnya

| Langkah | Rumus | Arti |
|---|---|---|
| 1 | G_k = F_k sekarang / F_k awal | Pertumbuhan tiap ukuran kinerja per saham |
| 2 | G = hasil kali G_k ^ bobot_k | Pertumbuhan gabungan (rata-rata geometrik) |
| 3 | P_teoretis = P_awal × G | Harga kalau rasio valuasinya tetap |
| 4 | M = median semua saham dari (P_sekarang / P_teoretis) | Perubahan rasio valuasi di pasar |
| 5 | P_diharapkan = P_teoretis × M ^ beta | Penyesuaian perilaku pasar |
| 6 | Selisih = P_sekarang / P_diharapkan − 1 | Bagian yang tidak dijelaskan kinerja maupun pasar |
| 7 | z = ln(P_sekarang / P_diharapkan) / (volatilitas × √tahun) | Selisih dibanding gerak wajarnya |

**Bobot:** laba bersih 40%, EBITDA operasi 35%, pendapatan 25%. Untuk bank: laba bersih 70%, pendapatan 30%. Kalau satu
ukuran tidak bisa dipakai, bobot sisanya dinaikkan secara proporsional.

**Yang dipakai**

- **P_awal:** harga penutupan mingguan 90 hari setelah tahun buku berakhir, saat laporannya sudah bisa dibaca investor.
- **Sekarang:** harga terakhir dan kinerja 12 bulan terakhir.
- **Per saham:** jumlah saham disesuaikan dengan stock split. Penerbitan saham baru membuat angka per saham turun.
- **Pendapatan dan EBITDA** hanya menghitung bagian pemegang saham perusahaan, menurut porsi ekuitasnya.
- **EBITDA operasi:** laba usaha ditambah penyusutan, tanpa untung atau rugi investasi. Definisinya sama untuk semua tahun
  dan untuk 12 bulan terakhir. Kalau penyusutannya tidak tersedia, EBITDA tidak dipakai. Kalau penyusutan dari Yahoo jelas keliru
  (EBITDA jadi lebih dari 35% di atas EBITDA versi Yahoo), dipakai versi Yahoo untuk semua periode perusahaan itu.
- **12 bulan terakhir** hanya dipakai kalau definisinya sama dengan angka tahunan. Kalau dua versi laba 12 bulan dari Yahoo
  berbeda lebih dari 10%, laba dibandingkan sampai tahun penuh terakhir saja.
- **Beta:** 0,67 × beta historis + 0,33, dibatasi 0,8 sampai 1,6. Beta historis dihitung terhadap IHSG.
- **Volatilitas:** simpangan baku return mingguan 3 tahun × √52.
- **Laporan dolar** dihitung dengan kurs pada akhir tiap periode.

**Kapan suatu ukuran tidak dipakai**

- Rugi di awal atau di akhir, karena pertumbuhannya tidak bermakna.
- Laba atau EBITDA di luar 0,5 sampai 2 kali biasanya (median tiga tahun terdekat) di awal atau di akhir. Tanpa aturan ini,
  satu untung atau rugi investasi bisa menentukan seluruh hasil.
- Penyajian laporan berubah sehingga angkanya tidak sebanding. Di grafik **Awal = 100**, garisnya tetap disambung kalau
  perusahaan menerbitkan angka tahun peralihan dalam dua versi (EMTK 2022, CPIN 2018). Rumusnya sendiri tidak memakai sambungan itu.

**Kapan disebut divergensi:** z di bawah −1 (harga tertinggal) atau di atas +1 (harga mendahului), **dan** minimal dua ukuran
kinerja bisa dipakai, **dan** masing-masing menunjuk arah yang sama.

## Pola yang dibaca

Naik atau turun berarti berubah minimal 5% per tahun.

| Pola | Laba per saham | Pendapatan | Harga |
|---|---|---|---|
| Laba naik, harga turun | Naik | | Turun |
| Pendapatan naik, laba turun, harga turun | Turun | Naik | Turun |
| Kinerja bertahan, harga turun | Stabil | atau naik | Turun |
| Laba turun, harga naik | Turun | | Naik |
| Laba naik, harga diam | Naik | | Datar |

Untuk pola kedua, aplikasi memeriksa EBITDA operasi. Kalau EBITDA tidak turun, labanya tertekan pos di bawah EBITDA:
penyusutan, bunga, pajak, atau investasi. Tabel **Dari EBITDA ke laba bersih** menunjukkan pos yang mana.

## Contoh: EMTK sejak laporan 2022

Harga per 23 Desember 2026. M dihitung ulang setiap pembaruan, jadi angka di aplikasi bisa bergeser sedikit dari contoh ini.

| Per saham | 2022 | Sekarang | Tumbuh | Bobot |
|---|---|---|---|---|
| Pendapatan | Rp 145,1 | Rp 253,8 | 1,750x | 41,7% |
| EBITDA operasi | Rp 10,3 | Rp 26,3 | 2,551x | 58,3% |
| Laba bersih | Rp 89,2 | Rp 1,6 | 0,018x | Tidak dipakai: di luar 0,5 sampai 2 kali biasanya |

1. G = 1,750^0,417 × 2,551^0,583 = **2,180**
2. P_teoretis = Rp 790 × 2,180 = **Rp 1.722**
3. M^beta = 0,614^1,226 = **0,550**
4. P_diharapkan = Rp 1.722 × 0,550 = **Rp 947**
5. Selisih = 234 / 947 − 1 = **−75,3%**
6. Gerak wajar = 55,5% × √3,73 = **1,073**
7. z = ln(234 / 947) / 1,073 = **−1,30**

Artinya: pendapatan dan EBITDA operasi per saham naik, tetapi harga turun lebih dalam daripada yang bisa dijelaskan pasar.
Skornya belum mencapai −2, jadi divergensinya ada tetapi tidak kuat. Kalau dibandingkan sejak laporan 2023, z-nya sekitar −1,2.

## Tabel tahun ke tahun

Halaman saham juga membandingkan tiap tahun dengan tahun sebelumnya: harga akhir tahun, pendapatan, EBITDA, dan laba.
**Berlawanan** berarti laba per saham dan harga bergerak ke arah berbeda, masing-masing minimal 5%. Tabel ini tidak memakai rumus di
atas dan tidak disesuaikan dengan pasar. Harganya harga akhir tahun, sedangkan P_awal di rumus adalah harga 90 hari kemudian.

## Pertanyaan yang mungkin diajukan klien

**Kenapa pakai median, bukan IHSG?** IHSG didominasi beberapa saham besar, dan kenaikannya mencampur pertumbuhan laba dengan
perubahan valuasi. Median rasio menangkap perubahan valuasi saja.

**Kenapa dipangkatkan beta?** Saham yang biasanya bergerak lebih besar dari pasar juga diharapkan berubah valuasinya lebih besar.
Beta disusutkan ke arah 1 karena beta historis cenderung kembali ke rata-rata.

**Kenapa volatilitas dikali akar waktu?** Untuk harga yang bergerak acak, simpangan bakunya tumbuh sebanding dengan akar waktu.

**Seberapa yakin z = −1?** Tidak terlalu. Pada harga acak, z di luar ±1 terjadi sekitar 1 dari 3 kali, dan di luar ±2 sekitar 1
dari 20 kali.

**Dari mana bobotnya?** Pertimbangan, bukan hasil optimasi. Laba paling dekat dengan nilai pemegang saham, EBITDA lebih tahan
terhadap pos luar biasa, dan pendapatan paling sulit terdistorsi. Karena itu setiap ukuran juga harus sepakat arahnya.

**Apakah sinyal ini terbukti untung?** Belum. Aplikasi menguji ulang rumusnya ke masa lalu pada setiap pembaruan dan menampilkan
hasilnya apa adanya. Gunakan untuk memilih saham yang perlu diteliti, bukan sebagai rekomendasi.

## Sumber data dan batasannya

- **Harga:** Yahoo Finance, sampai 10 tahun. Sudah disesuaikan dengan stock split. Harga yang jelas salah dibuang: satu minggu
  yang salah skala, dan semua harga sebelum lompatan yang tidak mungkin terjadi menurut batas auto reject BEI (misalnya BNBR
  sebelum Februari 2023). Versi termasuk dividen hanya untuk grafik.
- **Kinerja 2022 ke atas:** Yahoo Finance. Setiap tahun baru disimpan, jadi riwayatnya bertambah sendiri.
- **Kinerja 2020 dan 2021:** dataset publik di Kaggle, untuk 118 saham. Bukan sumber resmi. Sebuah deret hanya dipakai kalau
  angka 2022-nya cocok dengan Yahoo. Pada 27 Desember 2026, 21 angka dicek ke laporan perusahaan dan semuanya cocok dalam 1,2%.
- **Kinerja 2016 sampai 2019:** ikhtisar resmi perusahaan. Dari 2016: BBCA (laba), BBRI (laba), CPIN, EMTK, TLKM, MIKA (pendapatan),
  SILO (pendapatan, tanpa 2017). Sebagian: AALI, AKRA, ASII. Tahun lain bisa ditambahkan di `history_data.json` beserta sumbernya.
- Rumus ini tidak tahu berita, tata kelola, free float, atau rencana aksi korporasi.
- Dokumen ini bukan nasihat investasi. Sebelum disajikan ke klien, cocokkan angkanya dengan laporan resmi di BEI.
