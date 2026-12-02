"""Training-only word vocabulary and padding-aware BiLSTM screening."""
from __future__ import annotations
from collections import Counter
import re
import torch
from torch import nn
from torch.nn.utils.rnn import pack_padded_sequence
from chainshield.data.india_nepal import clean_text


def tokens(text):
    return re.findall(r"\w+|[^\w\s]",clean_text(text).casefold(),flags=re.UNICODE)


def build_vocabulary(texts,maximum=20000,minimum_frequency=2):
    if maximum<2 or minimum_frequency<1:
        raise ValueError("Invalid vocabulary limits")
    counts=Counter(token for text in texts for token in tokens(text))
    selected=sorted((token for token,count in counts.items() if count>=minimum_frequency),
                    key=lambda token:(-counts[token],token))[:maximum-2]
    return {"<pad>":0,"<unk>":1,**{token:i+2 for i,token in enumerate(selected)}}


def encode_texts(texts,vocabulary,maximum_length=128):
    if maximum_length<1 or vocabulary.get("<pad>")!=0 or vocabulary.get("<unk>")!=1:
        raise ValueError("Invalid encoding configuration")
    ids=[]
    masks=[]
    for text in texts:
        values=[vocabulary.get(token,1) for token in tokens(text)[:maximum_length]] or [1]
        ids.append(values+[0]*(maximum_length-len(values)))
        masks.append([1]*len(values)+[0]*(maximum_length-len(values)))
    return {"input_ids":torch.tensor(ids,dtype=torch.long),
            "attention_mask":torch.tensor(masks,dtype=torch.long)}


class BiLSTMClassifier(nn.Module):
    def __init__(self,vocabulary_size,number_of_labels,embedding_size=128,hidden_size=128,dropout=0.3):
        super().__init__()
        self.embedding=nn.Embedding(vocabulary_size,embedding_size,padding_idx=0)
        self.recurrent=nn.LSTM(embedding_size,hidden_size,batch_first=True,bidirectional=True)
        self.dropout=nn.Dropout(dropout)
        self.classifier=nn.Linear(hidden_size*2,number_of_labels)

    def forward(self,input_ids,attention_mask):
        lengths=attention_mask.sum(dim=1).clamp(min=1).cpu()
        embedded=self.embedding(input_ids)
        packed=pack_padded_sequence(embedded,lengths,batch_first=True,enforce_sorted=False)
        _,(hidden,_)=self.recurrent(packed)
        return self.classifier(self.dropout(torch.cat((hidden[-2],hidden[-1]),dim=1)))


def make_model(vocabulary,classes,spec):
    return BiLSTMClassifier(len(vocabulary),len(classes),spec["embedding_size"],
                           spec["hidden_size"],spec["dropout"])
