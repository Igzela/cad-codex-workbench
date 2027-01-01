"""V6 engineering sensitivity only. Dimensions in mm, pressure loss in kPa."""
from math import pi, log, log10, sqrt, exp, acos, hypot
from itertools import product
import csv
with open('tube_map.csv') as f:
    points = [(float(r['x_mm']), float(r['y_mm'])) for r in csv.DictReader(f)]
assert len(points)==392
span=2*max(hypot(*p) for p in points)/1000
nw=sum(y>200 for x,y in points)
Q=6.9444*2220*100
closed=Q/41700

def rate(w, gap, shell, lane, visc, od=25, bore=20, pairs=4):
    d=od/1000
    i=bore/1000
    rise=Q/(4170*w)
    z=hypot(100,rise)
    dt=z/log((220-100-rise+z)/(220-100-rise-z))
    u=w/(994*98*pi*i*i/4)
    re=u*i*994/.000727
    hi=.023*re**.8*(4170*.000727/.63)**.4*.63/i
    friction=.25/log10(.000045/(3.7*i)+5.74/re**.9)**2
    water=1.15*(friction*21.12/i+16)*994*u*u/2000+3.392*(w/closed)**2
    edge=.8-span-d
    sm=.160*(edge+span*(1-d/.032)+lane/1000)
    g=6.9444/sm
    rs=g*d/.000715
    assert 1000<rs<10000
    nc=.4/(.032*sqrt(.75))
    nwin=.8*(.2-(.8-span)/2)/(.032*sqrt(.75))
    sw=.16*(acos(.5)-sqrt(3)/4)-nw*pi*d*d/4
    sb=.4*shell/1000*2*pi/3
    tb=pi/4e6*((392-nw)*gap*(2*od+gap)+6*.6*32.6+3*.4*64.4)+.000062
    r=sb/(sb+tb)
    l=(sb+tb)/sm
    leak=.44*(1-r)+(1-.44*(1-r))*exp(-2.2*l)
    by=(edge+lane/1000)*.160/sm*(1-(2*pairs/nc)**(1/3))
    j=.321*(1.33*d/.032)**(1.45/(1+.14*rs**.519))*rs**(-.388)
    h=j*2220*g*(.000715*2220/.14)**(-2/3)*visc
    h*=leak*exp(-1.25*by)*(.55+.72*(1-2*nw/392))*(29+2*(245/160)**.4)/(29+2*245/160)
    k=1/(1/h+.0002+d/90*log(d/i)+d/i*(.000176+1/hi))
    f=.486*(1.33*d/.032)**(7/(1+.14*rs**.5))*rs**(-.152)
    base=4*f*nc*g*g/(2000*825*visc)
    rb=exp(-3.7*by)
    oil=(29*base*rb+30*(2+.6*nwin)*6.9444**2/(2000*825*sw*sm))*exp(-1.33*(1+r)*l**(.8-.15*(1+r)))
    oil+=2*base*(1+nwin/nc)*rb*(160/245)**1.8+.74
    return 30+rise,100*(k*pi*d*5.13*392*dt/Q-1),water,oil

def required(diameter,pitch,hole,pressure,c=.433):
    return c*diameter*sqrt(pressure/(151*(1-hole/pitch)))

if __name__=='__main__':
    import json
    nominal=rate(closed,.4,4.5,0,.96)
    assert 15<nominal[1]<35 and abs(nominal[1]-34.75648675)<1e-5
    assert abs(nominal[3]-3.45277-.740)<1e-5
    assert abs(nominal[2]-38.5030003-3.392)<1e-5
    print('nominal',closed,nominal)
    grid=product([.35,.4,.5,.575,.65],[3.8,4,4.5,5,5.5],[0,3.5,7],[.92,.94,.96],[24.95,25,25.05],[19.8,20,20.2],[3,4])
    runs=[(rate(closed,*a),a) for a in grid]
    assert len(runs)==4050
    for i,fn in [(1,min),(2,max),(3,max)]:
        print('extreme',i,fn(runs,key=lambda x:x[0][i]))
    assert all(t==40 and margin>=15 and water<50 and oil<50 for (t,margin,water,oil),_ in runs)
    for args in [(36.23,.4,4.5,0,.96),(closed,.4,4.5,32,.96),(closed,.5,5.5,7,.94),(closed,.4,5.5,7,.94,25,19.8,3)]:
        print('check',args,rate(*args))
    for d,p,b in [(800,32,25.4),(827,32,25.4),(827,31.9,25.55),(856,31.9,25.55)]:
        req=[required(d,p,b,x,c) for c in [.433,.556] for x in [.4,.5,.508]]
        print('D,p,b',d,p,b,'required at .4/.5/.508',*[round(t,3) for t in req])
        assert max(req)<75-.3-5-4
    temp=35+Q/(pi*.025*5.13*392)*(1.25*(.000176+1/5599.476)+.0125/90*log(1.25))
    print('wall',temp)
    for delta in [43.21,90-round(temp,2),100,140]:
        As=pi*7.7*807.7
        At=392*pi*(25**2-20**2)/4
        F=195000*12e-6*delta/(1/As+1/At)
        print("delta K",delta,12e-6*5130*delta,F/1000,F/As,F/At,F/392000)
    print('power', (4.19276745*6.9444/825+41.895*closed/994)/.75*7920)
    print('SCREEN PASS')
