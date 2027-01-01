import csv,math
from math import *
pts=[(float(t['x_mm'])/1000,float(t['y_mm'])/1000) for t in csv.DictReader(open('tube_map.csv'))]
assert len(pts)==392
d=.025;di=.020;s=.032;D=.8;B=.160;N=30;m=6.9444;rho=825;mu=.000715
A=pi*d*5.13*392;Q=m*2220*100;R=10;P=1/11;z=sqrt(101)
dt=90/log(10)*z/9*log((1-P)/(1-R*P))/log((2-P*(11-z))/(2-P*(11+z)))
u=36.97018705/994/(98*pi*di**2/4);Re=994*u*di/.000727
hi=.023*Re**.8*(4170*.000727/.63)**.4*.63/di
fr=.25/log10(.000045/(3.7*di)+5.74/Re**.9)**2
pt=1.15*(fr*21.12/di+16)*994*u*u/2000
ro=.0002+.0125/45*log(1.25)+1.25*(.000176+1/hi)
def rating(h):
 K=1/(1/h+ro);return [K,K*A*dt/1000,100*(K*A*dt/Q-1)]
for margin in [0,.15,.35]:
 k=Q*(1+margin)/A/dt
 print('critical margin,K,ho',margin,k,1/(1/k-ro))
print('A Q dt u hi pt',A,Q,dt,u,hi,pt)
D_otl=2*max(hypot(*p) for p in pts)+d
nw=sum(y>.2 for x,y in pts)
Sw=.4**2*(acos(.5)-.5*sqrt(.75))-nw*pi*d*d/4
print('window tubes, area, speed, D_otl',nw,Sw,m/Sw/rho,D_otl)
S0=(D-D_otl+(D_otl-d)*(s-d)/s)*B
Ssb=.4*.0045*(pi-acos(.5))
Ncc=.4/(s*sqrt(.75));Ncw=.8*(.2-(D-D_otl+d)/2)/(s*sqrt(.75))
print('Nc,Nw',Ncc,Ncw)
print('lane_m hole_m Jb_assumption Sm G Re Jc Jl Jb Js ho_ideal ho K Q_kW margin_pct dp_cross_kPa dp_window_kPa dp_end_kPa dp_total_kPa')
for lane in [0,.007,.032]:
 for hole in [.0254,.0255,.02565]:
  Sm=S0+B*lane;G=m/Sm;Rs=G*d/mu;Pr=mu*2220/.14
  assert 1000<Rs<10000
  j=.321*(1.33*d/s)**(1.45/(1+.14*Rs**.519))*Rs**(-.388)
  f=.486*(1.33*d/s)**(7/(1+.14*Rs**.5))*Rs**(-.152)
  hid=j*2220*G*Pr**(-2/3)*.96
  Jc=.55+.72*(1-2*nw/392)
  Stb=pi/4*(hole**2-d**2)*(392-nw)+pi/4*(6*(.0166**2-.016**2)+3*(.0324**2-.032**2))+.000062
  rl=(Ssb+Stb)/Sm;rs=Ssb/(Ssb+Stb)
  Jl=.44*(1-rs)+(1-.44*(1-rs))*exp(-2.2*rl)
  Js=(29+2*(.245/B)**.4)/(29+2*.245/B)
  Fb=(D-D_otl+lane)*B/Sm
  Rl=exp(-1.33*(1+rs)*rl**(.8-.15*(1+rs)))
  for bypass in [1-(8/Ncc)**(1/3.)]:
   Jb=exp(-1.25*Fb*bypass);Rb=exp(-3.7*Fb*bypass)
   h=hid*Jc*Jl*Jb*Js
   dp0=4*f*Ncc*G**2/(2000*rho*.96)
   dc=29*dp0*Rl*Rb
   dw=N*(2+.6*Ncw)*m*m/(2000*rho*Sw*Sm)*Rl
   de=dp0*(1+Ncw/Ncc)*Rb*2*(B/.245)**1.8
   print(' '.join(f'{i:.5f}' for i in [lane,hole,bypass,Sm,G,Rs,Jc,Jl,Jb,Js,hid,h,*rating(h),dc,dw,de,dc+dw+de]))
