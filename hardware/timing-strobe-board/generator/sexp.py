import re
class Sym(str):
    pass
def parse(text):
    i=0; n=len(text); stack=[[]]
    while i<n:
        c=text[i]
        if c.isspace(): i+=1
        elif c=='(':
            stack.append([]); i+=1
        elif c==')':
            l=stack.pop(); stack[-1].append(l); i+=1
        elif c=='"':
            j=i+1; buf=[]
            while text[j]!='"':
                if text[j]=='\\':
                    buf.append(text[j:j+2]); j+=2
                else:
                    buf.append(text[j]); j+=1
            s=''.join(buf)
            stack[-1].append(s); i=j+1
        else:
            j=i
            while j<n and not text[j].isspace() and text[j] not in '()': j+=1
            stack[-1].append(Sym(text[i:j])); i=j
    return stack[0][0]
def dump(x, ind=0):
    if isinstance(x, list):
        simple = all(not isinstance(e, list) for e in x)
        if simple:
            return '(' + ' '.join(dump(e) for e in x) + ')'
        out='(' + dump(x[0])
        rest=x[1:]
        k=0
        while k<len(rest) and not isinstance(rest[k], list):
            out+=' '+dump(rest[k]); k+=1
        for e in rest[k:]:
            out+='\n'+'  '*(ind+1)+dump(e, ind+1)
        out+='\n'+'  '*ind+')'
        return out
    if isinstance(x, Sym): return str(x)
    if isinstance(x, str): return '"'+x+'"'
    if isinstance(x, float):
        s=('%.4f'%x).rstrip('0').rstrip('.')
        return s if s not in ('-0','') else '0'
    return str(x)
def find(l, name):
    return [e for e in l if isinstance(e, list) and e and e[0]==name]
def first(l, name):
    r=find(l,name); return r[0] if r else None
