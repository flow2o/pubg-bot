# V13 callback xaritasi

Hamma `es:` callback bitta handlerdan (`esports.es_callback` → `ACTIONS`) o'tadi, shaxsiy chatda. Noma'lum callback ogohlantirish qaytaradi. T=turnir, J=jamoa, R=round, M=match, A=a'zo.

| Callback | Amal | Kim |
|---|---|---|
| `es:home` | Bosh menyu | hamma |
| `es:new_tournament` | Turnir nomi so'raladi | hamma |
| `es:format:<solo/duo/squad>` | Turnir yaratish | yaratuvchi (FSM) |
| `es:tournaments` | Mening turnirlarim | hamma |
| `es:browse` | Ochiq turnirlar | hamma |
| `es:tournament:<T>` | Boshqaruv (begonaga ochiq ko'rinish) | egasi/admin |
| `es:view:<T>` | Ochiq ko'rinish | hamma (draft: egasi) |
| `es:status:<T>:<holat>` | Holatni o'zgartirish | egasi/admin |
| `es:cancel:<T>` | Bekor qilish tasdig'i | egasi/admin |
| `es:sched:<T>` | Jadval kiritish | egasi/admin |
| `es:rules:<T>` | Reglament kiritish | egasi/admin |
| `es:register:<T>` | Jamoa tanlash | hamma |
| `es:register_team:<T>:<J>` | Jamoani yozish | jamoa egasi |
| `es:solo:<T>` | Solo yozilish | hamma |
| `es:wl:<T>:<J>` | Waitlist | jamoa egasi |
| `es:checkin:<T>:<J>` | Check-in | egasi/kapitan |
| `es:withdraw:<T>:<J>` | Chiqish | jamoa egasi |
| `es:entries:<T>` | Qatnashuvchilar | egasi/admin |
| `es:promote:<T>` | Waitlistdan qabul | egasi/admin |
| `es:noshow:<T>:<J>` | No-show | egasi/admin |
| `es:lock:<T>` | Roster lock | egasi/admin |
| `es:history:<T>` | Tarix | egasi/admin |
| `es:rounds:<T>` | Round/match ro'yxati | ko'ra oladiganlar |
| `es:addround:<T>` | Round qo'shish | egasi/admin |
| `es:addmatch:<R>` | Match qo'shish | egasi/admin |
| `es:match:<M>` | Match ekrani | ko'ra oladiganlar |
| `es:assign:<M>` | Slot biriktirish | egasi/admin |
| `es:room:<M>` | Room ID kiritish | egasi/admin |
| `es:myroom:<M>` | Room ma'lumoti | biriktirilgan a'zo |
| `es:result:<M>` | Natija kiritish | egasi/admin |
| `es:approve:<M>:<rev>` | Tasdiqlash | egasi/admin |
| `es:reject:<M>:<rev>` | Rad etish | egasi/admin |
| `es:lb:<T>:<team/player>` | Turnir reytingi | hamma |
| `es:top:<team/player>` | Umumiy reyting | hamma |
| `es:profile` | Profil | o'zi |
| `es:nick` | Nickname | o'zi |
| `es:teams` | Jamoalarim | o'zi |
| `es:new_team` | Jamoa yaratish | hamma |
| `es:team:<J>` | Jamoa ekrani | egasi/a'zo/admin |
| `es:add_member:<J>:<rol>` | O'yinchi qo'shish | egasi/admin |
| `es:me_captain:<J>` | O'zini kapitan qilish | egasi |
| `es:members:<J>` | A'zolar boshqaruvi | egasi/admin |
| `es:cap:<J>:<A>` | Kapitan almashtirish | egasi/admin |
| `es:rm:<J>:<A>` | Chiqarish | egasi/admin |
| `es:invite:<J>` | Taklif kodi | egasi/admin |
| `es:inv:<a/d>:<kod>` | Qabul/rad | taklif olgan |
| `es:tag:<J>` | Tag | egasi/admin |
| `es:logo:<J>` | Logo yuklash | egasi/admin |
| `es:showlogo:<J>` | Logoni ko'rish | egasi/a'zo |
| `es:transfers:<J>` | Transfer tarixi | egasi/a'zo |
| `es:leave:<J>` | Chiqish tasdig'i | a'zo |
| `es:leave_ok:<J>` | Chiqish | a'zo |
| `es:fa` | Free Agent ro'yxati | hamma |
| `es:fa_new` | Free Agent bo'lish | hamma |

## Yangi `nx:` callbacklar (mavjud prefikslar ichida)

| Callback | Fayl | Amal |
|---|---|---|
| `nx:ref:ledger` | referral_ui | Bonus tarixi |
| `nx:gwc:wn`, `nx:gwc:ref` | giveaway_ui | G'oliblar soni / referal sharti |
| `nx:gwm:hist:<id>` | giveaway_ui | Konkurs tarixi |
| `nx:gwj:ok:<id>`, `nx:gwj:no:<id>` | giveaway_ui | G'olib tasdig'i |

V11 ning `nx:ref:*`, `nx:gwc:*`, `nx:gwm:*`, `nx:gwj:*` va eski `es:*` callbacklari saqlangan.
